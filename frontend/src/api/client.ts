import axios from 'axios'

const api = axios.create({ baseURL: '/api/v1' })

export const uploadInvoice = async (file: File) => {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post('/invoices/upload', form)
  return data
}

export const listSampleInvoices = async () => {
  const { data } = await api.get('/invoices/samples')
  return data.samples as Array<{ filename: string; label: string; size_bytes: number }>
}

export const runSampleInvoice = async (filename: string) => {
  const { data } = await api.post(`/invoices/samples/${encodeURIComponent(filename)}/run`)
  return data
}

export const getSamplePDFUrl = (filename: string) =>
  `/api/v1/invoices/samples/${encodeURIComponent(filename)}/pdf`

export const getInvoiceStatus = async (id: string) => {
  const { data } = await api.get(`/invoices/${id}/status`)
  return data
}

export const getInvoiceDetail = async (id: string) => {
  const { data } = await api.get(`/invoices/${id}`)
  return data
}

export const listInvoices = async (params?: Record<string, string>) => {
  const { data } = await api.get('/invoices', { params })
  return data
}

export const getDashboardStats = async () => {
  const { data } = await api.get('/dashboard/stats')
  return data
}

export const submitReview = async (id: string, payload: object) => {
  const { data } = await api.post(`/invoices/${id}/review`, payload)
  return data
}

export const listVendors = async (q = '') => {
  const { data } = await api.get('/vendors', { params: { q } })
  return data
}

export const listPOs = async (params?: Record<string, string>) => {
  const { data } = await api.get('/purchase-orders', { params })
  return data
}

export const deleteInvoice = async (id: string) => {
  const { data } = await api.delete(`/invoices/${id}`)
  return data
}

export const uploadPOPDF = async (file: File) => {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post('/procurement/po/upload-pdf', form)
  return data
}

export const createPO = async (payload: object) => {
  const { data } = await api.post('/procurement/purchase-orders', payload)
  return data
}

export const deletePO = async (po_id: string) => {
  const { data } = await api.delete(`/procurement/purchase-orders/${po_id}`)
  return data
}

export const createVendor = async (payload: object) => {
  const { data } = await api.post('/procurement/vendors', payload)
  return data
}

export const deleteVendor = async (vendor_id: string) => {
  const { data } = await api.delete(`/procurement/vendors/${vendor_id}`)
  return data
}

export const getPDFUrl = (id: string) => `/api/v1/invoices/${id}/pdf`
