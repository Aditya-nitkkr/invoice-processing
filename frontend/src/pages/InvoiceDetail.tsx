import { useParams, Link, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { getInvoiceDetail, getPDFUrl, deleteInvoice } from '../api/client'
import { StateBadge, DecisionBadge, RuleBadge, Card, SectionTitle, FieldRow } from '../components/ui'
import { AlertTriangle, ArrowLeft, FileText, Loader2, Trash2, CheckCircle2, XCircle } from 'lucide-react'

const IN_PROGRESS_STATES = new Set([
  'RECEIVED', 'EXTRACTING', 'EXTRACTED', 'VALIDATING', 'VALIDATED',
  'MATCHING_PO', 'PO_MATCHED', 'DUPLICATE_CHECKED', 'DECISION_PENDING',
])

const STATE_STEP_MAP: Record<string, number> = {
  RECEIVED: 1, EXTRACTING: 2, EXTRACTED: 3,
  VALIDATING: 3, VALIDATED: 4, MATCHING_PO: 4,
  PO_MATCHED: 5, DUPLICATE_CHECKED: 5, DECISION_PENDING: 6,
  APPROVED: 7, REJECTED: 7, NEEDS_REVIEW: 7, FAILED: 7,
}
const TOTAL_STEPS = 6

function ProcessingBanner({ state }: { state: string }) {
  const step = STATE_STEP_MAP[state] ?? 1
  const pct = Math.round((step / TOTAL_STEPS) * 100)
  return (
    <div className="bg-blue-50 border border-blue-200 rounded-xl p-4 mb-6 flex items-start gap-3">
      <Loader2 className="w-5 h-5 text-blue-500 animate-spin mt-0.5 shrink-0" />
      <div className="flex-1">
        <p className="text-sm font-semibold text-blue-800">Processing in progress — <span className="font-mono">{state}</span></p>
        <p className="text-xs text-blue-600 mt-0.5">This page refreshes automatically every 5 seconds.</p>
        <div className="mt-2 w-full bg-blue-100 rounded-full h-1.5">
          <div className="bg-blue-500 h-1.5 rounded-full transition-all" style={{ width: `${pct}%` }} />
        </div>
      </div>
    </div>
  )
}

function ExtractionPanel({ data }: { data: any }) {
  if (!data) return <p className="text-gray-400 italic text-sm">Extraction not yet complete.</p>

  const fields = [
    ['Invoice Number', data.invoice_number?.value],
    ['Invoice Date', data.invoice_date?.value],
    ['Vendor Name', data.vendor_name?.value],
    ['Vendor GSTIN', data.vendor_gstin?.value],
    ['PO Number', data.po_number?.value],
    ['Currency', data.currency?.value],
    ['Subtotal', data.subtotal?.value],
    ['Total Amount', data.total_amount?.value],
    ['Tax Inclusive', data.tax_inclusive !== null ? String(data.tax_inclusive) : null],
  ]

  return (
    <dl className="divide-y divide-gray-50">
      {fields.map(([label, value]) => (
        <FieldRow key={label as string} label={label as string} value={value ?? undefined} isNull={value === null || value === undefined} />
      ))}
      {data.extraction_warnings?.length > 0 && (
        <div className="pt-3">
          <p className="text-xs font-medium text-yellow-700 mb-1">Extraction warnings:</p>
          {data.extraction_warnings.map((w: string, i: number) => (
            <p key={i} className="text-xs text-yellow-600">⚠ {w}</p>
          ))}
        </div>
      )}
    </dl>
  )
}

function ValidationPanel({ results }: { results: any }) {
  if (!results) return <p className="text-gray-400 italic text-sm">Validation not yet run.</p>
  const checks = results.results ?? []
  return (
    <div>
      <div className="flex gap-4 mb-4 text-sm">
        <span className="text-green-600 font-medium">✓ {results.passed} Passed</span>
        <span className="text-red-600 font-medium">✗ {results.failed} Failed</span>
        <span className="text-yellow-600 font-medium">⚠ {results.warnings} Warnings</span>
      </div>
      <div className="space-y-2">
        {checks.map((r: any) => (
          <div key={r.rule_id} className="bg-gray-50 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-1">
              <span className="font-mono text-xs text-gray-400">{r.rule_id}</span>
              <span className="text-sm font-medium text-gray-800">{r.rule_name}</span>
              <RuleBadge status={r.status} />
              <span className="ml-auto text-xs text-gray-400">{r.category}</span>
            </div>
            {r.failure_reason && <p className="text-xs text-red-600">{r.failure_reason}</p>}
            {r.suggested_action && <p className="text-xs text-blue-600 mt-1">→ {r.suggested_action}</p>}
          </div>
        ))}
      </div>
    </div>
  )
}

function POMatchPanel({ result }: { result: any }) {
  if (!result) return <p className="text-gray-400 italic text-sm">PO matching not yet run.</p>
  return (
    <div>
      <div className="flex gap-3 mb-4">
        <span className={`text-sm font-semibold px-3 py-1 rounded-full ${
          result.match_outcome === 'UNIQUE_MATCH' ? 'bg-green-100 text-green-700' : 'bg-yellow-100 text-yellow-700'
        }`}>{result.match_outcome}</span>
        {result.matched_po_id && (
          <span className="text-sm font-mono text-gray-700 bg-gray-100 px-3 py-1 rounded-full">
            PO: {result.matched_po_id}
          </span>
        )}
      </div>
      {result.amount_difference_pct !== null && (
        <div className="bg-gray-50 rounded p-3 mb-3 text-sm">
          <FieldRow label="Amount Difference" value={`${result.amount_difference?.toFixed(2)} (${result.amount_difference_pct?.toFixed(1)}%)`} />
          <FieldRow label="Within Tolerance" value={result.within_tolerance ? 'Yes' : 'No'} />
          <FieldRow label="Tolerance Used" value={`${result.tolerance_used}%`} />
        </div>
      )}
      {result.candidates?.length > 0 && (
        <div className="mt-3">
          <p className="text-xs font-medium text-gray-500 mb-2">Candidates ({result.candidates.length})</p>
          {result.candidates.slice(0, 5).map((c: any) => (
            <div key={c.po_id} className="text-xs bg-gray-50 rounded p-2 mb-1 flex items-center gap-3">
              <span className="font-mono font-semibold">{c.po_id}</span>
              <span className="text-gray-500">{c.vendor_name}</span>
              <span>Score: <strong>{(c.confidence_score * 100).toFixed(0)}%</strong></span>
              <span className="text-gray-400">Balance: {c.remaining_balance.toLocaleString()} {c.currency}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function DecisionPanel({ decision }: { decision: any }) {
  if (!decision) return <p className="text-gray-400 italic text-sm">Decision not yet made.</p>
  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <DecisionBadge outcome={decision.outcome} />
        <span className="text-sm text-gray-500">Confidence: <strong>{decision.confidence}</strong></span>
        <span className="text-xs text-gray-400">Policy v{decision.policy_version}</span>
      </div>

      {/* Prominent Inspection Officer Rejection Callout */}
      {decision.outcome === 'REJECT' && decision.reviewer_notes && (
        <div className="bg-red-50 border-2 border-red-300 rounded-xl p-4 mb-4 shadow-sm">
          <div className="flex items-center gap-2 text-red-800 font-bold text-sm mb-1">
            <XCircle className="w-5 h-5 text-red-600 shrink-0" />
            <span>Inspection Officer Rejection Reason</span>
          </div>
          <p className="text-sm text-red-900 font-medium pl-7">{decision.reviewer_notes}</p>
          {decision.reviewed_by && (
            <p className="text-xs text-red-600 pl-7 mt-2">
              Rejected by Officer: <span className="font-mono font-semibold">{decision.reviewed_by}</span>
            </p>
          )}
        </div>
      )}

      {/* Prominent Inspection Officer Approval Callout */}
      {decision.outcome === 'APPROVE' && (decision.reviewer_notes || decision.reviewed_by) && (
        <div className="bg-green-50 border-2 border-green-300 rounded-xl p-4 mb-4 shadow-sm">
          <div className="flex items-center gap-2 text-green-800 font-bold text-sm mb-1">
            <CheckCircle2 className="w-5 h-5 text-green-600 shrink-0" />
            <span>Inspection Officer Approval Justification</span>
          </div>
          <p className="text-sm text-green-900 font-medium pl-7">
            {decision.reviewer_notes || 'Approved after manual inspection and validation.'}
          </p>
          {decision.reviewed_by && (
            <p className="text-xs text-green-700 pl-7 mt-2">
              Approved by Officer: <span className="font-mono font-semibold">{decision.reviewed_by}</span>
            </p>
          )}
        </div>
      )}

      {/* General summary box */}
      <div className="bg-gray-50 border border-gray-200 rounded-lg p-4 mb-4">
        <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1">Decision Summary</p>
        <p className="text-sm text-gray-800">{decision.summary}</p>
      </div>

      {decision.unresolved_issues?.length > 0 && (
        <div className="bg-yellow-50 border border-yellow-200 rounded-lg p-3 mb-4">
          <p className="text-xs font-semibold text-yellow-800 mb-2">Unresolved Issues:</p>
          {decision.unresolved_issues.map((issue: string, i: number) => (
            <p key={i} className="text-xs text-yellow-700">• {issue}</p>
          ))}
        </div>
      )}
      <div className="space-y-2">
        {decision.rules_evaluated?.map((r: any) => (
          <div key={r.rule_id} className="text-xs bg-gray-50 rounded p-2">
            <div className="flex gap-2 items-center mb-1">
              <span className="font-mono text-gray-400">{r.rule_id}</span>
              <span className="font-medium">{r.rule_name}</span>
              <RuleBadge status={r.status} />
            </div>
            <p className="text-gray-600">{r.explanation}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

function Timeline({ history }: { history: any[] }) {
  return (
    <div className="space-y-3">
      {history.map((t: any, i: number) => (
        <div key={i} className="flex gap-3">
          <div className="flex flex-col items-center">
            <div className={`w-3 h-3 rounded-full mt-0.5 ${
              t.status === 'SUCCESS' ? 'bg-green-400' :
              t.status === 'FAILED' ? 'bg-red-400' : 'bg-gray-300'
            }`} />
            {i < history.length - 1 && <div className="flex-1 w-px bg-gray-200 mt-1" />}
          </div>
          <div className="pb-3 flex-1">
            <p className="text-sm font-medium text-gray-800">{t.stage}</p>
            <p className="text-xs text-gray-400">
              {t.started_at ? new Date(t.started_at).toLocaleTimeString() : ''} ·
              {t.duration_ms ? ` ${t.duration_ms}ms` : ''}
            </p>
            {t.error_detail && <p className="text-xs text-red-500 mt-1">{t.error_detail}</p>}
          </div>
          <span className={`text-xs font-medium ${t.status === 'SUCCESS' ? 'text-green-600' : 'text-red-500'}`}>
            {t.to_state}
          </span>
        </div>
      ))}
    </div>
  )
}

export default function InvoiceDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const inProgress = IN_PROGRESS_STATES.has(id ?? '')

  const { data: invoice, isLoading } = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => getInvoiceDetail(id!),
    // Poll while in-progress states; slower when terminal
    refetchInterval: (query) => {
      const state = (query.state.data as any)?.workflow_state
      return state && IN_PROGRESS_STATES.has(state) ? 3000 : 10000
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (invId: string) => deleteInvoice(invId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      navigate('/invoices')
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to delete invoice.')
    },
  })

  const handleDelete = () => {
    if (confirm(`Are you sure you want to permanently delete invoice ${invoice?.invoice_number || id}?`)) {
      deleteMutation.mutate(id!)
    }
  }

  if (isLoading) return <div className="p-8 text-gray-400">Loading invoice…</div>
  if (!invoice) return <div className="p-8 text-red-500">Invoice not found.</div>

  const needsReview = invoice.workflow_state === 'NEEDS_REVIEW'
  const isInProgress = IN_PROGRESS_STATES.has(invoice.workflow_state)
  const isFailed = invoice.workflow_state === 'FAILED'

  return (
    <div className="p-8">
      {/* Processing banner */}
      {isInProgress && <ProcessingBanner state={invoice.workflow_state} />}
      {isFailed && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6">
          <p className="text-sm font-semibold text-red-800">Processing failed</p>
          {invoice.last_error && <p className="text-xs text-red-600 mt-1">{invoice.last_error}</p>}
        </div>
      )}
      {/* Header */}
      <div className="flex items-center gap-4 mb-6">
        <Link to="/invoices" className="text-gray-400 hover:text-gray-600">
          <ArrowLeft className="w-5 h-5" />
        </Link>
        <div className="flex-1">
          <h1 className="text-xl font-bold text-gray-900">
            {invoice.invoice_number ?? <span className="text-red-400 italic">No invoice number</span>}
          </h1>
          <p className="text-sm text-gray-500">
            {invoice.extracted_vendor_name ?? 'Unknown vendor'} ·
            <span className="font-mono ml-2 text-xs">{invoice.processing_id}</span>
          </p>
        </div>
        <StateBadge state={invoice.workflow_state} />
        {needsReview && (
          <Link to={`/invoices/${id}/review`}
            className="flex items-center gap-2 bg-yellow-500 hover:bg-yellow-600 text-white px-4 py-2 rounded-lg text-sm font-medium">
            <AlertTriangle className="w-4 h-4" />
            Review Required
          </Link>
        )}
        <button
          onClick={handleDelete}
          disabled={deleteMutation.isPending}
          title="Delete Invoice"
          className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium text-red-600 hover:bg-red-50 border border-red-200 transition-colors disabled:opacity-50"
        >
          <Trash2 className="w-4 h-4" />
          {deleteMutation.isPending ? 'Deleting…' : 'Delete'}
        </button>
      </div>

      <div className="grid grid-cols-3 gap-6">
        {/* Left column */}
        <div className="col-span-2 space-y-6">
          {/* Decision */}
          <Card className="p-5">
            <SectionTitle>Final Decision</SectionTitle>
            <DecisionPanel decision={invoice.decision} />
          </Card>

          {/* Validation */}
          <Card className="p-5">
            <SectionTitle>Validation Report</SectionTitle>
            <ValidationPanel results={invoice.validation_results} />
          </Card>

          {/* PO Match */}
          <Card className="p-5">
            <SectionTitle>PO Matching</SectionTitle>
            <POMatchPanel result={invoice.po_match_result} />
          </Card>

          {/* Duplicate */}
          {invoice.duplicate_result && (
            <Card className="p-5">
              <SectionTitle>Duplicate Detection</SectionTitle>
              <div className="text-sm">
                <span className={invoice.duplicate_result.is_duplicate ? 'text-red-600 font-semibold' : 'text-green-600 font-semibold'}>
                  {invoice.duplicate_result.is_duplicate
                    ? `⚠ ${invoice.duplicate_result.duplicate_type} Duplicate Detected`
                    : '✓ No Duplicate Found'}
                </span>
                {invoice.duplicate_result.matches?.map((m: any, i: number) => (
                  <div key={i} className="mt-2 text-xs bg-red-50 rounded p-2">
                    Matched: {m.matched_processing_id} · Type: {m.duplicate_type}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Timeline */}
          <Card className="p-5">
            <SectionTitle>Processing Timeline</SectionTitle>
            <Timeline history={invoice.workflow_history ?? []} />
          </Card>
        </div>

        {/* Right column */}
        <div className="space-y-6">
          {/* PDF preview */}
          <Card>
            <div className="px-5 py-4 border-b border-gray-100">
              <h2 className="font-semibold text-gray-900 text-sm">Original PDF</h2>
            </div>
            <div className="p-4">
              <iframe
                src={getPDFUrl(invoice.processing_id)}
                className="w-full h-72 rounded border border-gray-200"
                title="Invoice PDF"
              />
              <a href={getPDFUrl(invoice.processing_id)} target="_blank" rel="noreferrer"
                className="mt-2 flex items-center gap-1 text-xs text-brand-600 hover:underline">
                <FileText className="w-3 h-3" /> Open full PDF
              </a>
            </div>
          </Card>

          {/* Extracted fields */}
          <Card className="p-5">
            <SectionTitle>Extracted Data</SectionTitle>
            <ExtractionPanel data={invoice.extracted_data} />
          </Card>

          {/* Summary */}
          <Card className="p-5">
            <SectionTitle>Invoice Summary</SectionTitle>
            <dl className="space-y-1">
              <FieldRow label="Amount" value={invoice.total_amount ? `${invoice.currency} ${Number(invoice.total_amount).toLocaleString()}` : undefined} isNull={!invoice.total_amount} />
              <FieldRow label="PO" value={invoice.matched_po_id ?? undefined} isNull={!invoice.matched_po_id} />
              <FieldRow label="Doc Type" value={invoice.doc_type} />
              <FieldRow label="File Hash" value={invoice.file_hash?.substring(0, 16) + '…'} />
              <FieldRow label="Uploaded" value={new Date(invoice.created_at).toLocaleString()} />
            </dl>
          </Card>
        </div>
      </div>
    </div>
  )
}
