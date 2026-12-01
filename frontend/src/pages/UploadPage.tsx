import { useState, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { uploadInvoice, listSampleInvoices, runSampleInvoice, getSamplePDFUrl } from '../api/client'
import { Upload, FileText, CheckCircle, AlertCircle, Loader2, Play, ExternalLink } from 'lucide-react'
import { Card } from '../components/ui'
import clsx from 'clsx'

type State = 'idle' | 'uploading' | 'success' | 'error'

export default function UploadPage() {
  const navigate = useNavigate()
  const [state, setState] = useState<State>('idle')
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [runningSample, setRunningSample] = useState<string | null>(null)
  const [sampleError, setSampleError] = useState('')

  const { data: samples, isLoading: samplesLoading } = useQuery({
    queryKey: ['sample-invoices'],
    queryFn: listSampleInvoices,
  })

  const handleRunSample = async (filename: string) => {
    setRunningSample(filename)
    setSampleError('')
    try {
      const res = await runSampleInvoice(filename)
      setResult(res)
      setState('success')
      setTimeout(() => navigate(`/invoices/${res.processing_id}`), 1000)
    } catch (e: any) {
      setSampleError(e.response?.data?.detail ?? `Failed to run ${filename}`)
    } finally {
      setRunningSample(null)
    }
  }

  const handleFile = async (file: File) => {
    if (!file.name.endsWith('.pdf')) {
      setError('Only PDF files are accepted.')
      return
    }
    setState('uploading')
    setError('')
    try {
      const res = await uploadInvoice(file)
      setResult(res)
      setState('success')
      // Auto-navigate to detail after 1.5s
      setTimeout(() => navigate(`/invoices/${res.processing_id}`), 1500)
    } catch (e: any) {
      setError(e.response?.data?.detail ?? 'Upload failed. Please try again.')
      setState('error')
    }
  }

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file) handleFile(file)
  }, [])

  return (
    <div className="p-8 max-w-2xl mx-auto">
      <h1 className="text-2xl font-bold text-gray-900 mb-2">Upload Invoice</h1>
      <p className="text-sm text-gray-500 mb-8">Upload a PDF invoice for automated processing. Machine-readable and scanned PDFs are both supported.</p>

      <Card className="p-8">
        <label
          className={clsx(
            'flex flex-col items-center justify-center border-2 border-dashed rounded-xl p-12 cursor-pointer transition-colors',
            dragging ? 'border-brand-500 bg-brand-50' : 'border-gray-300 hover:border-brand-400 hover:bg-gray-50'
          )}
          onDragOver={e => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <input type="file" accept=".pdf,application/pdf" className="sr-only"
            onChange={e => { const f = e.target.files?.[0]; if (f) handleFile(f) }} />

          {state === 'idle' && (
            <>
              <Upload className="w-12 h-12 text-gray-400 mb-4" />
              <p className="text-gray-700 font-medium">Drop PDF here or click to browse</p>
              <p className="text-xs text-gray-400 mt-2">Maximum 25 MB · PDF only</p>
            </>
          )}

          {state === 'uploading' && (
            <>
              <Loader2 className="w-12 h-12 text-brand-500 mb-4 animate-spin" />
              <p className="text-brand-700 font-medium">Uploading and starting processing…</p>
            </>
          )}

          {state === 'success' && (
            <>
              <CheckCircle className="w-12 h-12 text-green-500 mb-4" />
              <p className="text-green-700 font-medium">Invoice received!</p>
              <p className="text-xs text-gray-500 mt-1">ID: {result?.processing_id}</p>
              <p className="text-xs text-gray-400 mt-1">Redirecting to invoice detail…</p>
            </>
          )}

          {state === 'error' && (
            <>
              <AlertCircle className="w-12 h-12 text-red-500 mb-4" />
              <p className="text-red-700 font-medium text-center">{error}</p>
              <button
                type="button"
                className="text-xs text-gray-500 mt-3 underline hover:text-gray-700"
                onClick={e => { e.preventDefault(); e.stopPropagation(); setState('idle'); setError('') }}>
                Try again
              </button>
            </>
          )}
        </label>

        {/* Info boxes */}
        <div className="mt-6 grid grid-cols-2 gap-4 text-sm">
          {[
            ['Machine-readable PDFs', 'Text is extracted directly with PyMuPDF for high accuracy.'],
            ['Scanned PDFs', 'OCR (Tesseract) extracts text from image-based pages.'],
            ['Smart Extraction', 'Regex + heuristics extract structured fields from machine-readable invoices instantly.'],
            ['Human Review', 'Ambiguous or missing fields pause processing for your correction.'],
          ].map(([title, desc]) => (
            <div key={title} className="bg-gray-50 rounded-lg p-3">
              <div className="flex items-center gap-2 mb-1">
                <FileText className="w-3.5 h-3.5 text-brand-500" />
                <span className="font-medium text-gray-700 text-xs">{title}</span>
              </div>
              <p className="text-xs text-gray-500">{desc}</p>
            </div>
          ))}
        </div>
      </Card>

      {/* Built-in Sample Invoices for One-Click Testing */}
      <Card className="p-6 mt-6">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-base font-semibold text-gray-900">Test with Built-in Sample Invoices</h2>
          <span className="text-xs text-gray-400">
            {samples?.length ?? 0} PDFs available
          </span>
        </div>
        <p className="text-xs text-gray-500 mb-4">
          Run any pre-loaded sample PDF from <span className="font-mono">sample_data/invoices/</span> directly through the pipeline without uploading a file.
        </p>

        {sampleError && (
          <div className="mb-4 bg-red-50 border border-red-200 text-red-700 text-xs p-3 rounded-lg">
            {sampleError}
          </div>
        )}

        {samplesLoading ? (
          <div className="text-xs text-gray-400 py-4">Loading sample PDFs…</div>
        ) : !samples?.length ? (
          <div className="text-xs text-gray-400 py-4">No sample PDFs found in sample_data/invoices/.</div>
        ) : (
          <div className="divide-y divide-gray-100 max-h-80 overflow-y-auto border border-gray-200 rounded-lg">
            {samples.map((s) => {
              const isRunning = runningSample === s.filename
              return (
                <div
                  key={s.filename}
                  className="flex items-center justify-between px-4 py-2.5 hover:bg-gray-50 transition-colors"
                >
                  <div className="min-w-0 pr-3">
                    <p className="text-sm font-medium text-gray-800 truncate">{s.label}</p>
                    <p className="text-xs text-gray-400 font-mono truncate">
                      {s.filename} · {(s.size_bytes / 1024).toFixed(1)} KB
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <a
                      href={getSamplePDFUrl(s.filename)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-gray-600 border border-gray-200 rounded-lg hover:bg-gray-100 transition-colors"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      View
                    </a>
                    <button
                      type="button"
                      disabled={runningSample !== null || state === 'uploading'}
                      onClick={() => handleRunSample(s.filename)}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium bg-brand-600 hover:bg-brand-700 text-white rounded-lg transition-colors disabled:opacity-50"
                    >
                      {isRunning ? (
                        <>
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          Running…
                        </>
                      ) : (
                        <>
                          <Play className="w-3.5 h-3.5" />
                          Run Test
                        </>
                      )}
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </Card>
    </div>
  )
}
