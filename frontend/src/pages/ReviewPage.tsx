import { useState } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { getInvoiceDetail, submitReview, listPOs, listVendors } from '../api/client'
import { Card, SectionTitle, FieldRow } from '../components/ui'
import { ArrowLeft, CheckCircle2, AlertTriangle, Save, XCircle, ShoppingCart, Zap } from 'lucide-react'
import clsx from 'clsx'

export default function ReviewPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [reviewerId, setReviewerId] = useState('ap_officer_1')
  const [corrections, setCorrections] = useState<Record<string, string>>({})
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [selectedPo, setSelectedPo] = useState('')
  const [selectedVendor, setSelectedVendor] = useState('')
  const [action, setAction] = useState<'RESUME' | 'APPROVE_OVERRIDE' | 'REJECT'>('RESUME')
  const [decisionReason, setDecisionReason] = useState('')
  const [submissionError, setSubmissionError] = useState('')
  const [appliedInfo, setAppliedInfo] = useState('')

  const { data: invoice, isLoading } = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => getInvoiceDetail(id!),
  })

  const { data: vendors } = useQuery({
    queryKey: ['vendors'],
    queryFn: () => listVendors(),
  })

  const { data: pos } = useQuery({
    queryKey: ['pos'],
    queryFn: () => listPOs(),
  })

  const mutation = useMutation({
    mutationFn: (payload: any) => submitReview(id!, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoice', id] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      navigate(`/invoices/${id}`)
    },
    onError: (err: any) => {
      setSubmissionError(err.response?.data?.detail || 'Failed to submit review.')
    },
  })

  if (isLoading) return <div className="p-8 text-gray-500">Loading invoice review details...</div>
  if (!invoice) return <div className="p-8 text-red-500">Invoice not found.</div>

  const extracted = invoice.extracted_data || {}
  const valResults = invoice.validation_results?.results || []
  const poResult = invoice.po_match_result || {}
  const vendorResult = invoice.validation_results?.vendor_verification || {}
  const decision = invoice.decision || {}

  const failedValidationIssues = valResults
    .filter((r: any) => r.status === 'FAIL')
    .map((r: any) => `${r.rule_id} (${r.rule_name}): ${r.failure_reason || 'Failed check'}`)

  const unresolvedIssues: string[] = Array.from(
    new Set([...(decision.unresolved_issues || []), ...failedValidationIssues])
  )

  const handleFieldChange = (fieldName: string, value: string, reason?: string) => {
    setCorrections((prev) => ({ ...prev, [fieldName]: value }))
    if (reason !== undefined) {
      setReasons((prev) => ({ ...prev, [fieldName]: reason }))
    }
  }

  const handleApplyPO = (po: any) => {
    setSelectedPo(po.po_id)
    setSelectedVendor(po.vendor_id)
    const matchingVendor = vendors?.find((v: any) => v.vendor_id === po.vendor_id)
    setCorrections((prev) => ({
      ...prev,
      po_number: po.po_id,
      ...(matchingVendor ? { vendor_name: matchingVendor.name } : {}),
    }))
    setReasons((prev) => ({
      ...prev,
      po_number: 'Auto-resolved using procurement PO registry',
      ...(matchingVendor ? { vendor_name: 'Verified vendor name from PO' } : {}),
    }))
    setAppliedInfo(`Applied procurement data from ${po.po_id}. Vendor & PO associations updated.`)
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setSubmissionError('')

    if (action === 'REJECT' && !decisionReason.trim()) {
      setSubmissionError('Please enter the rejection reason explaining why this invoice is rejected.')
      return
    }

    if (action === 'APPROVE_OVERRIDE' && !decisionReason.trim()) {
      setSubmissionError('Please enter the approval justification explaining why this invoice is manually approved.')
      return
    }

    if (
      action === 'RESUME' &&
      !extracted.invoice_number?.value &&
      !(corrections.invoice_number ?? '').trim()
    ) {
      setSubmissionError(
        'Invoice Number is still missing. Please enter the Invoice Number in Field Corrections below before re-evaluating (or select Manual Override).'
      )
      return
    }

    const correctionList = Object.entries(corrections)
      .filter(([_, val]) => val.trim() !== '')
      .map(([field_name, corrected_value]) => ({
        field_name,
        corrected_value,
        correction_reason: reasons[field_name] || 'Manual AP correction',
      }))

    const payload = {
      reviewer_id: reviewerId,
      corrections: correctionList,
      selected_po_id: selectedPo || undefined,
      selected_vendor_id: selectedVendor || undefined,
      action,
      decision_reason: decisionReason.trim() || undefined,
    }

    mutation.mutate(payload)
  }

  return (
    <div className="p-8 max-w-5xl mx-auto">
      <div className="flex items-center gap-4 mb-6">
        <Link to={`/invoices/${id}`} className="text-gray-400 hover:text-gray-600">
          <ArrowLeft className="w-5 h-5" />
        </Link>
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Manual Review & Correction</h1>
          <p className="text-sm text-gray-500">
            Invoice: <span className="font-mono font-medium">{invoice.invoice_number || 'Missing Number'}</span> ({invoice.processing_id})
          </p>
        </div>
      </div>

      {unresolvedIssues.length > 0 && (
        <div className="mb-6 bg-amber-50 border border-amber-200 rounded-xl p-4">
          <div className="flex items-center gap-2 mb-2 text-amber-800 font-semibold text-sm">
            <AlertTriangle className="w-4 h-4 text-amber-600" />
            Unresolved Issues Requiring Human Intervention:
          </div>
          <ul className="list-disc list-inside text-xs text-amber-700 space-y-1">
            {unresolvedIssues.map((issue: string, idx: number) => (
              <li key={idx}>{issue}</li>
            ))}
          </ul>
        </div>
      )}

      {submissionError && (
        <div className="mb-6 bg-red-50 border border-red-200 text-red-700 text-sm p-4 rounded-xl">
          {submissionError}
        </div>
      )}

      {appliedInfo && (
        <div className="mb-6 bg-green-50 border border-green-200 text-green-800 text-sm p-4 rounded-xl flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-5 h-5 text-green-600" />
            <span>{appliedInfo}</span>
          </div>
          <button
            type="button"
            onClick={() => setAppliedInfo('')}
            className="text-xs text-green-700 underline font-semibold"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Procurement Data Quick Resolver Panel */}
      <Card className="p-5 mb-6 border-blue-200 bg-blue-50/30">
        <div className="flex items-center gap-2 mb-2">
          <ShoppingCart className="w-5 h-5 text-brand-600" />
          <SectionTitle>Procurement Data Reference & Auto-Resolver</SectionTitle>
        </div>
        <p className="text-xs text-gray-600 mb-3">
          Select any verified purchase order below to resolve missing PO references, vendor discrepancies, or line item mismatches.
        </p>

        <div className="grid grid-cols-2 gap-3 max-h-56 overflow-y-auto">
          {pos?.map((p: any) => {
            const vName = vendors?.find((v: any) => v.vendor_id === p.vendor_id)?.name || p.vendor_id
            const isSelected = (selectedPo || invoice.matched_po_id) === p.po_id
            return (
              <div
                key={p.po_id}
                className={clsx(
                  'border rounded-lg p-3 text-xs transition-colors flex justify-between items-center',
                  isSelected ? 'border-brand-500 bg-brand-50' : 'border-gray-200 bg-white hover:border-gray-300'
                )}
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold text-gray-800">{p.po_id}</span>
                    <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                      p.status === 'OPEN' ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-600'
                    }`}>{p.status}</span>
                  </div>
                  <p className="text-gray-600 font-medium truncate max-w-[180px] mt-0.5">{vName}</p>
                  <p className="text-gray-400 mt-0.5">
                    Remaining: <strong className="text-green-700">{p.remaining_balance?.toLocaleString()} {p.currency}</strong>
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => handleApplyPO(p)}
                  className="flex items-center gap-1 bg-brand-600 hover:bg-brand-700 text-white px-2.5 py-1.5 rounded text-xs font-medium transition-colors"
                >
                  <Zap className="w-3 h-3" />
                  Auto-Resolve
                </button>
              </div>
            )
          })}
        </div>
      </Card>

      <form onSubmit={handleSubmit} className="space-y-6">
        <Card className="p-5">
          <SectionTitle>Reviewer Credentials & Final Decision Directives</SectionTitle>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-gray-700 mb-1">Reviewer Identity / User ID</label>
              <input
                type="text"
                required
                value={reviewerId}
                onChange={(e) => setReviewerId(e.target.value)}
                placeholder="e.g. ap_lead_sarah"
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              />
              <p className="text-xs text-gray-400 mt-1">Recorded in immutable audit logs with timestamp.</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-700 mb-1">Target Action</label>
              <select
                value={action}
                onChange={(e: any) => setAction(e.target.value)}
                className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
              >
                <option value="RESUME">Save Corrections & Re-evaluate Workflow (Recommended)</option>
                <option value="APPROVE_OVERRIDE">Manual Override: Force APPROVE</option>
                <option value="REJECT">Manual Override: Force REJECT</option>
              </select>
              <p className="text-xs text-gray-400 mt-1">Re-evaluating validates corrections against company rules.</p>
            </div>
          </div>

          <div className="mt-4 pt-4 border-t border-gray-100">
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              {action === 'REJECT' && (
                <span className="text-red-700 font-bold flex items-center gap-1.5">
                  <XCircle className="w-4 h-4 text-red-600" /> Rejection Reason (Required in Final Decision) *
                </span>
              )}
              {action === 'APPROVE_OVERRIDE' && (
                <span className="text-green-700 font-bold flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-green-600" /> Approval Justification (Required in Final Decision) *
                </span>
              )}
              {action === 'RESUME' && (
                <span className="text-gray-700 flex items-center gap-1.5">
                  Officer Inspection Notes / Justification (Optional - reflected in Final Decision)
                </span>
              )}
            </label>
            <textarea
              rows={2}
              value={decisionReason}
              onChange={(e) => setDecisionReason(e.target.value)}
              placeholder={
                action === 'REJECT'
                  ? 'State why this invoice is rejected (e.g. Non-compliant GST rates, unapproved expenses, duplicate billing)...'
                  : action === 'APPROVE_OVERRIDE'
                  ? 'State why manual approval is granted (e.g. Verified with Procurement VP, variance within authorized policy waiver)...'
                  : 'Add any remarks or justification notes (will be reflected in the final decision after workflow re-evaluation)...'
              }
              className={clsx(
                'w-full border rounded-lg px-3 py-2 text-sm focus:ring-2 focus:outline-none transition-colors',
                action === 'REJECT'
                  ? 'border-red-300 focus:ring-red-500 bg-red-50/20'
                  : action === 'APPROVE_OVERRIDE'
                  ? 'border-green-300 focus:ring-green-500 bg-green-50/20'
                  : 'border-gray-300 focus:ring-blue-500'
              )}
            />
            <p className="text-xs text-gray-400 mt-1">
              {action === 'REJECT'
                ? 'This rejection reason will be permanently updated and highlighted in the Final Decision.'
                : action === 'APPROVE_OVERRIDE'
                ? 'This approval justification will be permanently updated and highlighted in the Final Decision.'
                : 'Any inspection notes provided here will be preserved and reflected in the Final Decision.'}
            </p>
          </div>
        </Card>

        <Card className="p-5">
          <SectionTitle>Vendor Matching & Verification</SectionTitle>
          <div className="text-sm mb-3">
            <span className="text-gray-500">Extracted Name: </span>
            <span className="font-semibold text-gray-800">{extracted.vendor_name?.value || 'null'}</span>
            <span className="text-gray-500 ml-4">Extracted GSTIN: </span>
            <span className="font-semibold text-gray-800">{extracted.vendor_gstin?.value || 'null'}</span>
          </div>

          {vendorResult.needs_review && (
            <div className="bg-yellow-50 border border-yellow-200 text-yellow-800 text-xs p-3 rounded-lg mb-3">
              {vendorResult.review_reason}
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-gray-700 mb-1">Override / Select Vendor from Registry</label>
            <select
              value={selectedVendor || invoice.matched_vendor_id || ''}
              onChange={(e) => setSelectedVendor(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
            >
              <option value="">-- Keep Current / None --</option>
              {vendors?.map((v: any) => (
                <option key={v.vendor_id} value={v.vendor_id}>
                  {v.name} ({v.vendor_id}) — Status: {v.approval_status} {v.gstin ? `— GSTIN: ${v.gstin}` : ''}
                </option>
              ))}
            </select>
          </div>
        </Card>

        <Card className="p-5">
          <SectionTitle>Purchase Order Association</SectionTitle>
          <div className="text-sm mb-3">
            <span className="text-gray-500">Extracted PO Reference: </span>
            <span className="font-semibold text-gray-800">{extracted.po_number?.value || 'null'}</span>
            <span className="text-gray-500 ml-4">Match Outcome: </span>
            <span className="font-semibold text-gray-800">{poResult.match_outcome || 'N/A'}</span>
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-700 mb-1">Select / Associate Purchase Order</label>
            <select
              value={selectedPo || invoice.matched_po_id || ''}
              onChange={(e) => setSelectedPo(e.target.value)}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-blue-500 focus:outline-none"
            >
              <option value="">-- No Matching PO --</option>
              {pos?.map((p: any) => (
                <option key={p.po_id} value={p.po_id}>
                  {p.po_id} (Vendor: {p.vendor_id}) — Balance: {p.remaining_balance?.toLocaleString()} {p.currency} ({p.status})
                </option>
              ))}
            </select>
          </div>
        </Card>

        <Card className="p-5">
          <SectionTitle>Field Corrections</SectionTitle>
          <p className="text-xs text-gray-500 mb-4">
            Enter corrections below. The original extracted values will be preserved in the audit log.
          </p>
          <div className="space-y-4">
            {[
              { key: 'invoice_number', label: 'Invoice Number', current: extracted.invoice_number?.value },
              { key: 'invoice_date', label: 'Invoice Date', current: extracted.invoice_date?.value },
              { key: 'total_amount', label: 'Total Amount', current: extracted.total_amount?.value },
              { key: 'subtotal', label: 'Subtotal', current: extracted.subtotal?.value },
              { key: 'currency', label: 'Currency', current: extracted.currency?.value },
              { key: 'po_number', label: 'PO Reference', current: extracted.po_number?.value },
            ].map(({ key, label, current }) => {
              const isMissing = (current === null || current === undefined || current === '') && !(corrections[key] ?? '').trim()
              return (
              <div
                key={key}
                className={clsx(
                  'grid grid-cols-12 gap-3 items-center border-b border-gray-100 pb-3 last:border-0',
                  isMissing && 'bg-amber-50/60 -mx-2 px-2 py-2 rounded-lg border border-amber-200'
                )}
              >
                <div className="col-span-3">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs font-medium text-gray-700">{label}</span>
                    {isMissing && (
                      <span className="px-1.5 py-0.5 text-[10px] font-semibold bg-amber-200 text-amber-900 rounded">
                        Missing
                      </span>
                    )}
                  </div>
                  <div className="text-xs text-gray-400">Current: {current !== null && current !== undefined ? String(current) : '<null>'}</div>
                </div>
                <div className="col-span-4">
                  <input
                    type="text"
                    placeholder={isMissing ? `Required: Enter ${label}` : `Correct ${label}`}
                    value={corrections[key] ?? ''}
                    onChange={(e) => handleFieldChange(key, e.target.value)}
                    className={clsx(
                      'w-full border rounded-lg px-3 py-1.5 text-xs focus:ring-2 focus:outline-none',
                      isMissing
                        ? 'border-amber-400 bg-white focus:ring-amber-500'
                        : 'border-gray-300 focus:ring-blue-500'
                    )}
                  />
                </div>
                <div className="col-span-5">
                  <input
                    type="text"
                    placeholder="Reason for change (e.g. OCR misread)"
                    value={reasons[key] ?? ''}
                    onChange={(e) => {
                      const val = e.target.value
                      setReasons((prev) => ({ ...prev, [key]: val }))
                    }}
                    className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-xs text-gray-600 focus:outline-none"
                  />
                </div>
              </div>
              )
            })}
          </div>
        </Card>

        <div className="flex justify-end gap-3 pt-2">
          <Link
            to={`/invoices/${id}`}
            className="px-4 py-2 border border-gray-300 rounded-lg text-sm font-medium text-gray-700 hover:bg-gray-50"
          >
            Cancel
          </Link>
          <button
            type="submit"
            disabled={mutation.isPending}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 text-white px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
          >
            <Save className="w-4 h-4" />
            {mutation.isPending ? 'Submitting...' : 'Submit Review'}
          </button>
        </div>
      </form>
    </div>
  )
}
