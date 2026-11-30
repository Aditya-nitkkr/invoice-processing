import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { listPOs, listVendors, uploadPOPDF, createPO, deletePO, createVendor, deleteVendor } from '../api/client'
import { Card, SectionTitle } from '../components/ui'
import { Upload, FileText, CheckCircle2, AlertCircle, Loader2, Plus, Trash2, Building2, ShoppingCart, Eye } from 'lucide-react'
import clsx from 'clsx'

export default function ProcurementPage() {
  const queryClient = useQueryClient()
  const [activeTab, setActiveTab] = useState<'upload' | 'pos' | 'vendors'>('upload')

  // Upload PO PDF Form State
  const [uploadState, setUploadState] = useState<'idle' | 'uploading' | 'success' | 'error'>('idle')
  const [uploadedPO, setUploadedPO] = useState<any>(null)
  const [uploadError, setUploadError] = useState('')
  const [dragging, setDragging] = useState(false)

  // New PO Modal / Form
  const [showPOForm, setShowPOForm] = useState(false)
  const [poForm, setPoForm] = useState({
    po_id: '',
    vendor_id: '',
    approved_amount: '',
    currency: 'INR',
    description: '',
  })

  // New Vendor Form
  const [showVendorForm, setShowVendorForm] = useState(false)
  const [vendorForm, setVendorForm] = useState({
    vendor_id: '',
    name: '',
    gstin: '',
    payment_terms: 'Net 30',
  })

  // Selected PO for viewing line items
  const [selectedPOForDetail, setSelectedPOForDetail] = useState<any>(null)

  const { data: pos, isLoading: loadingPOs } = useQuery({
    queryKey: ['pos'],
    queryFn: () => listPOs(),
  })

  const { data: vendors, isLoading: loadingVendors } = useQuery({
    queryKey: ['vendors'],
    queryFn: () => listVendors(),
  })

  const handlePOFile = async (file: File) => {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setUploadError('Only PDF Purchase Order forms are accepted.')
      return
    }
    setUploadState('uploading')
    setUploadError('')
    try {
      const res = await uploadPOPDF(file)
      setUploadedPO(res.po)
      setUploadState('success')
      queryClient.invalidateQueries({ queryKey: ['pos'] })
      queryClient.invalidateQueries({ queryKey: ['vendors'] })
    } catch (e: any) {
      setUploadError(e.response?.data?.detail || 'Failed to upload and parse PO PDF.')
      setUploadState('error')
    }
  }

  const createPOMutation = useMutation({
    mutationFn: (payload: any) => createPO(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pos'] })
      setShowPOForm(false)
      setPoForm({ po_id: '', vendor_id: '', approved_amount: '', currency: 'INR', description: '' })
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to create PO.')
    },
  })

  const deletePOMutation = useMutation({
    mutationFn: (po_id: string) => deletePO(po_id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pos'] })
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to delete PO.')
    },
  })

  const createVendorMutation = useMutation({
    mutationFn: (payload: any) => createVendor(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vendors'] })
      setShowVendorForm(false)
      setVendorForm({ vendor_id: '', name: '', gstin: '', payment_terms: 'Net 30' })
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to create vendor.')
    },
  })

  const deleteVendorMutation = useMutation({
    mutationFn: (vendor_id: string) => deleteVendor(vendor_id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vendors'] })
    },
    onError: (err: any) => {
      alert(err.response?.data?.detail || 'Failed to delete vendor.')
    },
  })

  return (
    <div className="p-8 max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Procurement & PO Management</h1>
          <p className="text-sm text-gray-500 mt-1">
            Upload vendor Purchase Order PDF forms or register procurement contracts to auto-match and resolve invoice discrepancies.
          </p>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-gray-200 mb-6 gap-6">
        <button
          onClick={() => setActiveTab('upload')}
          className={clsx(
            'flex items-center gap-2 pb-3 text-sm font-medium border-b-2 transition-colors',
            activeTab === 'upload'
              ? 'border-brand-600 text-brand-600'
              : 'border-transparent text-gray-500 hover:text-gray-700'
          )}
        >
          <Upload className="w-4 h-4" />
          Upload PO PDF Form
        </button>

        <button
          onClick={() => setActiveTab('pos')}
          className={clsx(
            'flex items-center gap-2 pb-3 text-sm font-medium border-b-2 transition-colors',
            activeTab === 'pos'
              ? 'border-brand-600 text-brand-600'
              : 'border-transparent text-gray-500 hover:text-gray-700'
          )}
        >
          <ShoppingCart className="w-4 h-4" />
          Purchase Orders ({pos?.length ?? 0})
        </button>

        <button
          onClick={() => setActiveTab('vendors')}
          className={clsx(
            'flex items-center gap-2 pb-3 text-sm font-medium border-b-2 transition-colors',
            activeTab === 'vendors'
              ? 'border-brand-600 text-brand-600'
              : 'border-transparent text-gray-500 hover:text-gray-700'
          )}
        >
          <Building2 className="w-4 h-4" />
          Vendors ({vendors?.length ?? 0})
        </button>
      </div>

      {/* TAB 1: Upload PO PDF Form */}
      {activeTab === 'upload' && (
        <div className="grid grid-cols-3 gap-6">
          <div className="col-span-2">
            <Card className="p-8">
              <SectionTitle>Upload Purchase Order Form (PDF)</SectionTitle>
              <p className="text-xs text-gray-500 mb-6">
                Drag and drop your vendor Purchase Order PDF. The system automatically parses the PO number, vendor details, line items, and approved limits.
              </p>

              <label
                className={clsx(
                  'flex flex-col items-center justify-center border-2 border-dashed rounded-xl p-10 cursor-pointer transition-colors',
                  dragging ? 'border-brand-500 bg-brand-50' : 'border-gray-300 hover:border-brand-400 hover:bg-gray-50'
                )}
                onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault()
                  setDragging(false)
                  const f = e.dataTransfer.files[0]
                  if (f) handlePOFile(f)
                }}
              >
                <input
                  type="file"
                  accept=".pdf,application/pdf"
                  className="sr-only"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) handlePOFile(f)
                  }}
                />

                {uploadState === 'idle' && (
                  <>
                    <Upload className="w-10 h-10 text-gray-400 mb-3" />
                    <p className="text-gray-700 font-medium text-sm">Drop Purchase Order PDF here or click to browse</p>
                    <p className="text-xs text-gray-400 mt-1">Standard PO PDF forms supported</p>
                  </>
                )}

                {uploadState === 'uploading' && (
                  <>
                    <Loader2 className="w-10 h-10 text-brand-500 mb-3 animate-spin" />
                    <p className="text-brand-700 font-medium text-sm">Extracting PO numbers and vendor details…</p>
                  </>
                )}

                {uploadState === 'success' && (
                  <>
                    <CheckCircle2 className="w-10 h-10 text-green-500 mb-3" />
                    <p className="text-green-700 font-semibold text-sm">PO Registered in Procurement Database!</p>
                    <p className="text-xs text-gray-500 mt-1">PO #{uploadedPO?.po_id}</p>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        setUploadState('idle')
                        setUploadedPO(null)
                      }}
                      className="mt-3 text-xs text-brand-600 underline"
                    >
                      Upload another PO
                    </button>
                  </>
                )}

                {uploadState === 'error' && (
                  <>
                    <AlertCircle className="w-10 h-10 text-red-500 mb-3" />
                    <p className="text-red-700 font-medium text-sm">{uploadError}</p>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        setUploadState('idle')
                      }}
                      className="mt-3 text-xs text-gray-500 underline"
                    >
                      Try again
                    </button>
                  </>
                )}
              </label>

              {uploadedPO && (
                <div className="mt-6 bg-green-50 border border-green-200 rounded-xl p-4">
                  <p className="text-sm font-semibold text-green-800 mb-2">Extracted PO Details:</p>
                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <div><span className="text-gray-500">PO Number:</span> <span className="font-mono font-medium">{uploadedPO.po_id}</span></div>
                    <div><span className="text-gray-500">Vendor:</span> <span className="font-medium">{uploadedPO.vendor_name}</span></div>
                    <div><span className="text-gray-500">Approved Amount:</span> <span className="font-medium">{uploadedPO.currency} {uploadedPO.approved_amount?.toLocaleString()}</span></div>
                    <div><span className="text-gray-500">Line Items:</span> <span className="font-medium">{uploadedPO.line_items_count} items</span></div>
                  </div>
                </div>
              )}
            </Card>
          </div>

          <div className="space-y-4">
            <Card className="p-5">
              <SectionTitle>Why Upload PO Forms?</SectionTitle>
              <div className="space-y-3 text-xs text-gray-600">
                <div className="flex gap-2">
                  <div className="w-1.5 h-1.5 rounded-full bg-brand-500 mt-1.5 shrink-0" />
                  <p><strong>Auto 3-Way Matching:</strong> Uploaded POs provide ground truth for line items and amounts.</p>
                </div>
                <div className="flex gap-2">
                  <div className="w-1.5 h-1.5 rounded-full bg-brand-500 mt-1.5 shrink-0" />
                  <p><strong>Fix Invoice Errors:</strong> Mismatched invoice prices or missing PO numbers can be resolved with 1 click during Manual Review.</p>
                </div>
                <div className="flex gap-2">
                  <div className="w-1.5 h-1.5 rounded-full bg-brand-500 mt-1.5 shrink-0" />
                  <p><strong>Budget Control:</strong> Prevents overbilling beyond approved purchase limits.</p>
                </div>
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* TAB 2: Purchase Orders Table */}
      {activeTab === 'pos' && (
        <div>
          <div className="flex justify-between items-center mb-4">
            <p className="text-xs text-gray-500">Active contracts and purchase orders available for 3-way matching.</p>
            <button
              onClick={() => setShowPOForm(true)}
              className="flex items-center gap-1.5 bg-brand-600 hover:bg-brand-700 text-white text-xs px-3 py-2 rounded-lg font-medium"
            >
              <Plus className="w-3.5 h-3.5" />
              Create Purchase Order
            </button>
          </div>

          {showPOForm && (
            <Card className="p-5 mb-6 border-brand-200 bg-brand-50/20">
              <SectionTitle>New Purchase Order</SectionTitle>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  createPOMutation.mutate({
                    po_id: poForm.po_id,
                    vendor_id: poForm.vendor_id,
                    approved_amount: parseFloat(poForm.approved_amount),
                    currency: poForm.currency,
                    description: poForm.description,
                  })
                }}
                className="grid grid-cols-4 gap-4 mt-3"
              >
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">PO ID *</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. PO-2026-006"
                    value={poForm.po_id}
                    onChange={(e) => setPoForm({ ...poForm, po_id: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Vendor *</label>
                  <select
                    required
                    value={poForm.vendor_id}
                    onChange={(e) => setPoForm({ ...poForm, vendor_id: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  >
                    <option value="">-- Select Vendor --</option>
                    {vendors?.map((v: any) => (
                      <option key={v.vendor_id} value={v.vendor_id}>{v.name} ({v.vendor_id})</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Approved Amount *</label>
                  <input
                    type="number"
                    step="any"
                    required
                    placeholder="e.g. 50000"
                    value={poForm.approved_amount}
                    onChange={(e) => setPoForm({ ...poForm, approved_amount: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  />
                </div>
                <div className="flex items-end gap-2">
                  <button
                    type="submit"
                    disabled={createPOMutation.isPending}
                    className="bg-brand-600 text-white px-4 py-1.5 rounded text-xs font-medium hover:bg-brand-700"
                  >
                    Save PO
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowPOForm(false)}
                    className="border border-gray-300 px-3 py-1.5 rounded text-xs text-gray-600 hover:bg-gray-50"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </Card>
          )}

          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50">
                  <tr>
                    {['PO Number', 'Vendor ID', 'Status', 'Approved Amount', 'Remaining Balance', 'Currency', 'Actions'].map((h) => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {loadingPOs && (
                    <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-400">Loading purchase orders…</td></tr>
                  )}
                  {pos?.map((po: any) => (
                    <tr key={po.po_id} className="hover:bg-gray-50 transition-colors">
                      <td className="px-4 py-3 font-mono font-medium text-xs text-gray-800">{po.po_id}</td>
                      <td className="px-4 py-3 text-xs text-gray-600">{po.vendor_id}</td>
                      <td className="px-4 py-3">
                        <span className={`text-xs px-2.5 py-0.5 rounded-full font-medium ${
                          po.status === 'OPEN' ? 'bg-green-100 text-green-700' :
                          po.status === 'PARTIALLY_INVOICED' ? 'bg-blue-100 text-blue-700' : 'bg-gray-100 text-gray-600'
                        }`}>
                          {po.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs font-semibold text-gray-900">
                        {po.approved_amount?.toLocaleString()} {po.currency}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-green-700">
                        {po.remaining_balance?.toLocaleString()} {po.currency}
                      </td>
                      <td className="px-4 py-3 text-xs text-gray-500">{po.currency}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => setSelectedPOForDetail(po)}
                            title="View PO Details"
                            className="text-gray-400 hover:text-brand-600 p-1"
                          >
                            <Eye className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => {
                              if (confirm(`Delete Purchase Order ${po.po_id}?`)) {
                                deletePOMutation.mutate(po.po_id)
                              }
                            }}
                            title="Delete PO"
                            className="text-gray-400 hover:text-red-600 p-1"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {!loadingPOs && !pos?.length && (
                    <tr><td colSpan={7} className="px-4 py-6 text-center text-gray-400">No purchase orders found.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* TAB 3: Vendors Table */}
      {activeTab === 'vendors' && (
        <div>
          <div className="flex justify-between items-center mb-4">
            <p className="text-xs text-gray-500">Verified vendors registered in the procurement master registry.</p>
            <button
              onClick={() => setShowVendorForm(true)}
              className="flex items-center gap-1.5 bg-brand-600 hover:bg-brand-700 text-white text-xs px-3 py-2 rounded-lg font-medium"
            >
              <Plus className="w-3.5 h-3.5" />
              Register Vendor
            </button>
          </div>

          {showVendorForm && (
            <Card className="p-5 mb-6 border-brand-200 bg-brand-50/20">
              <SectionTitle>Register Vendor</SectionTitle>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  createVendorMutation.mutate({
                    vendor_id: vendorForm.vendor_id,
                    name: vendorForm.name,
                    gstin: vendorForm.gstin || undefined,
                    payment_terms: vendorForm.payment_terms,
                  })
                }}
                className="grid grid-cols-4 gap-4 mt-3"
              >
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Vendor ID *</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. VEND-ACME-01"
                    value={vendorForm.vendor_id}
                    onChange={(e) => setVendorForm({ ...vendorForm, vendor_id: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Company Name *</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Acme Supplies Pvt Ltd"
                    value={vendorForm.name}
                    onChange={(e) => setVendorForm({ ...vendorForm, name: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">GSTIN</label>
                  <input
                    type="text"
                    placeholder="e.g. 29AAAAA1234A1Z5"
                    value={vendorForm.gstin}
                    onChange={(e) => setVendorForm({ ...vendorForm, gstin: e.target.value })}
                    className="w-full border border-gray-300 rounded px-3 py-1.5 text-xs"
                  />
                </div>
                <div className="flex items-end gap-2">
                  <button
                    type="submit"
                    disabled={createVendorMutation.isPending}
                    className="bg-brand-600 text-white px-4 py-1.5 rounded text-xs font-medium hover:bg-brand-700"
                  >
                    Save Vendor
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowVendorForm(false)}
                    className="border border-gray-300 px-3 py-1.5 rounded text-xs text-gray-600 hover:bg-gray-50"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </Card>
          )}

          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50">
                  <tr>
                    {['Vendor ID', 'Company Name', 'GSTIN', 'Approval Status', 'Payment Terms', 'Actions'].map((h) => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {loadingVendors && (
                    <tr><td colSpan={6} className="px-4 py-6 text-center text-gray-400">Loading vendors…</td></tr>
                  )}
                  {vendors?.map((v: any) => (
                    <tr key={v.vendor_id} className="hover:bg-gray-50 transition-colors">
                      <td className="px-4 py-3 font-mono font-medium text-xs text-gray-800">{v.vendor_id}</td>
                      <td className="px-4 py-3 font-medium text-xs text-gray-900">{v.name}</td>
                      <td className="px-4 py-3 font-mono text-xs text-gray-500">{v.gstin || '—'}</td>
                      <td className="px-4 py-3">
                        <span className={`text-xs px-2.5 py-0.5 rounded-full font-medium ${
                          v.approval_status === 'APPROVED' ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
                        }`}>
                          {v.approval_status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-gray-500">{v.payment_terms || 'Net 30'}</td>
                      <td className="px-4 py-3">
                        <button
                          onClick={() => {
                            if (confirm(`Delete Vendor ${v.name} (${v.vendor_id})?`)) {
                              deleteVendorMutation.mutate(v.vendor_id)
                            }
                          }}
                          title="Delete Vendor"
                          className="text-gray-400 hover:text-red-600 p-1"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                  {!loadingVendors && !vendors?.length && (
                    <tr><td colSpan={6} className="px-4 py-6 text-center text-gray-400">No vendors found.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* PO Line Items Modal */}
      {selectedPOForDetail && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl max-w-lg w-full p-6">
            <div className="flex justify-between items-center mb-4">
              <h3 className="font-bold text-gray-900 text-base">Purchase Order: {selectedPOForDetail.po_id}</h3>
              <button
                onClick={() => setSelectedPOForDetail(null)}
                className="text-gray-400 hover:text-gray-600 text-sm font-semibold"
              >
                ✕
              </button>
            </div>
            <div className="text-xs space-y-2 mb-4">
              <p><span className="text-gray-500">Vendor ID:</span> <strong>{selectedPOForDetail.vendor_id}</strong></p>
              <p><span className="text-gray-500">Total Approved:</span> <strong>{selectedPOForDetail.approved_amount?.toLocaleString()} {selectedPOForDetail.currency}</strong></p>
              <p><span className="text-gray-500">Remaining Balance:</span> <strong className="text-green-600">{selectedPOForDetail.remaining_balance?.toLocaleString()} {selectedPOForDetail.currency}</strong></p>
              {selectedPOForDetail.description && <p className="text-gray-600">{selectedPOForDetail.description}</p>}
            </div>
            <div className="border-t border-gray-100 pt-3">
              <p className="text-xs font-semibold text-gray-700 mb-2">Line Items ({selectedPOForDetail.line_items?.length || 0}):</p>
              <div className="max-h-48 overflow-y-auto space-y-1.5 text-xs">
                {selectedPOForDetail.line_items?.map((item: any, idx: number) => (
                  <div key={idx} className="bg-gray-50 p-2 rounded flex justify-between">
                    <div>
                      <p className="font-medium text-gray-800">{item.description}</p>
                      <p className="text-gray-400">Qty: {item.quantity} × {item.unit_price}</p>
                    </div>
                    <span className="font-mono font-medium">{item.line_total?.toLocaleString()}</span>
                  </div>
                ))}
                {!selectedPOForDetail.line_items?.length && (
                  <p className="text-gray-400 italic">No individual line items registered.</p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
