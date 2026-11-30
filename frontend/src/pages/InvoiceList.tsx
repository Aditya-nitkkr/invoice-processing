import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { listInvoices, deleteInvoice } from '../api/client'
import { Link } from 'react-router-dom'
import { StateBadge, Card } from '../components/ui'
import { Search, Trash2 } from 'lucide-react'

const STATES = ['', 'APPROVED', 'REJECTED', 'NEEDS_REVIEW', 'FAILED', 'RECEIVED', 'EXTRACTING']

export default function InvoiceList() {
  const [stateFilter, setStateFilter] = useState('')
  const [vendorFilter, setVendorFilter] = useState('')
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const queryClient = useQueryClient()

  const { data, isLoading } = useQuery({
    queryKey: ['invoices', stateFilter, vendorFilter],
    queryFn: () => listInvoices({
      ...(stateFilter && { state: stateFilter }),
      ...(vendorFilter && { vendor: vendorFilter }),
    }),
    refetchInterval: 8000,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteInvoice(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      setDeletingId(null)
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to delete invoice.')
      setDeletingId(null)
    },
  })

  const handleDelete = (id: string, invoiceNum?: string) => {
    if (confirm(`Are you sure you want to permanently delete invoice ${invoiceNum || id}?`)) {
      setDeletingId(id)
      deleteMutation.mutate(id)
    }
  }

  return (
    <div className="p-8">
      <h1 className="text-2xl font-bold text-gray-900 mb-6">All Invoices</h1>

      {/* Filters */}
      <div className="flex gap-3 mb-6">
        <div className="relative">
          <Search className="absolute left-3 top-2.5 w-4 h-4 text-gray-400" />
          <input
            className="pl-9 pr-4 py-2 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
            placeholder="Filter by vendor"
            value={vendorFilter}
            onChange={e => setVendorFilter(e.target.value)}
          />
        </div>
        <select
          className="border border-gray-300 rounded-lg text-sm px-3 py-2 focus:outline-none focus:ring-2 focus:ring-brand-500"
          value={stateFilter}
          onChange={e => setStateFilter(e.target.value)}
        >
          {STATES.map(s => <option key={s} value={s}>{s || 'All States'}</option>)}
        </select>
      </div>

      <Card>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50">
              <tr>
                {['Processing ID', 'Invoice #', 'Vendor', 'Amount', 'Date', 'Type', 'Status', ''].map(h => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {isLoading && (
                <tr><td colSpan={8} className="px-4 py-8 text-center text-gray-400">Loading…</td></tr>
              )}
              {data?.invoices?.map((inv: any) => (
                <tr key={inv.processing_id} className="hover:bg-gray-50 transition-colors">
                  <td className="px-4 py-3 font-mono text-xs text-gray-500">{inv.processing_id}</td>
                  <td className="px-4 py-3">{inv.invoice_number ?? <span className="text-red-400 italic text-xs">missing</span>}</td>
                  <td className="px-4 py-3 max-w-[160px] truncate">{inv.vendor_name ?? '—'}</td>
                  <td className="px-4 py-3 font-mono text-xs">
                    {inv.total_amount ? `${inv.currency} ${inv.total_amount.toLocaleString()}` : '—'}
                  </td>
                  <td className="px-4 py-3 text-xs text-gray-500">
                    {new Date(inv.created_at).toLocaleDateString()}
                  </td>
                  <td className="px-4 py-3 text-xs">{inv.doc_type}</td>
                  <td className="px-4 py-3"><StateBadge state={inv.workflow_state} /></td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex items-center justify-end gap-3">
                      <Link to={`/invoices/${inv.processing_id}`}
                        className="text-brand-600 hover:text-brand-700 font-medium text-xs">View →</Link>
                      <button
                        onClick={() => handleDelete(inv.processing_id, inv.invoice_number)}
                        disabled={deletingId === inv.processing_id}
                        title="Delete Invoice"
                        className="text-gray-400 hover:text-red-600 transition-colors p-1 rounded hover:bg-red-50 disabled:opacity-40"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {!isLoading && !data?.invoices?.length && (
                <tr><td colSpan={8} className="px-4 py-8 text-center text-gray-400">No invoices found.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="px-6 py-3 border-t border-gray-100 text-xs text-gray-400">
          {data?.total ?? 0} total invoices
        </div>
      </Card>
    </div>
  )
}
