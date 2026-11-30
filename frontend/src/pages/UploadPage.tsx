import { useState, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { uploadInvoice } from '../api/client'
import { Upload, FileText, CheckCircle, AlertCircle, Loader2 } from 'lucide-react'
import { Card } from '../components/ui'
import clsx from 'clsx'

type State = 'idle' | 'uploading' | 'success' | 'error'

export default function UploadPage() {
  const navigate = useNavigate()
  const [state, setState] = useState<State>('idle')
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)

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
    </div>
  )
}
