import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import InvoiceList from './pages/InvoiceList'
import InvoiceDetail from './pages/InvoiceDetail'
import UploadPage from './pages/UploadPage'
import ReviewPage from './pages/ReviewPage'
import ProcurementPage from './pages/ProcurementPage'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="invoices" element={<InvoiceList />} />
          <Route path="invoices/:id" element={<InvoiceDetail />} />
          <Route path="invoices/:id/review" element={<ReviewPage />} />
          <Route path="upload" element={<UploadPage />} />
          <Route path="procurement" element={<ProcurementPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
