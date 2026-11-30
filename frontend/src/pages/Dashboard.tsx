import { useQuery } from '@tanstack/react-query'
import { getDashboardStats, listInvoices } from '../api/client'
import { FileText, CheckCircle, XCircle, AlertTriangle, Clock, Upload } from 'lucide-react'
import { Link } from 'react-router-dom'
import { StateBadge, Card } from '../components/ui'

function StatCard({ label, value, icon: Icon, color }: {
  label: string; value: number; icon: React.ElementType; color: string
}) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-gray-500">{label}</p>
          <p className={`text-3xl font-bold mt-1 ${color}`}>{value}</p>
        </div>
        <Icon className={`w-8 h-8 ${color} opacity-70`} />
      </div>
    </Card>
  )
}

export default function Dashboard() {
  const { data: stats } = useQuery({ queryKey: ['stats'], queryFn: getDashboardStats, refetchInterval: 5000 })
  const { data: recent } = useQuery({ queryKey: ['invoices', 'recent'], queryFn: () => listInvoices({ limit: '10' }), refetchInterval: 5000 })

  return (
    <div className="p-8">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">AP Dashboard</h1>
          <p className="text-sm text-gray-500 mt-1">AI-powered invoice processing overview</p>
        </div>
        <Link to="/upload"
          className="flex items-center gap-2 bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors">
          <Upload className="w-4 h-4" />
          Upload Invoice
        </Link>
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
        <StatCard label="Total Invoices" value={stats?.total ?? 0} icon={FileText} color="text-gray-700" />
        <StatCard label="Approved" value={stats?.approved ?? 0} icon={CheckCircle} color="text-green-600" />
        <StatCard label="Rejected" value={stats?.rejected ?? 0} icon={XCircle} color="text-red-600" />
        <StatCard label="Needs Review" value={stats?.needs_review ?? 0} icon={AlertTriangle} color="text-yellow-600" />
      </div>
      <div className="grid grid-cols-2 gap-4 mb-8">
        <StatCard label="Processing" value={stats?.processing ?? 0} icon={Clock} color="text-blue-600" />
        <StatCard label="Failed" value={stats?.failed ?? 0} icon={XCircle} color="text-gray-500" />
      </div>

      {/* Recent invoices table */}
      <Card>
        <div className="px-6 py-4 border-b border-gray-200">
          <h2 className="font-semibold text-gray-900">Recent Invoices</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-gray-50">
              <tr>
                {['Processing ID', 'Invoice #', 'Vendor', 'Amount', 'Status', ''].map(h => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wide">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {recent?.invoices?.map((inv: any) => (
                <tr key={inv.processing_id} className="hover:bg-gray-50 transition-colors">
                  <td className="px-4 py-3 font-mono text-xs text-gray-600">{inv.processing_id}</td>
                  <td className="px-4 py-3">{inv.invoice_number ?? <span className="text-red-400 italic">missing</span>}</td>
                  <td className="px-4 py-3">{inv.vendor_name ?? '—'}</td>
                  <td className="px-4 py-3">
                    {inv.total_amount ? `${inv.currency ?? ''} ${inv.total_amount.toLocaleString()}` : '—'}
                  </td>
                  <td className="px-4 py-3"><StateBadge state={inv.workflow_state} /></td>
                  <td className="px-4 py-3">
                    <Link to={`/invoices/${inv.processing_id}`}
                      className="text-brand-600 hover:text-brand-700 font-medium text-xs">View →</Link>
                  </td>
                </tr>
              ))}
              {!recent?.invoices?.length && (
                <tr><td colSpan={6} className="px-4 py-8 text-center text-gray-400">No invoices yet. Upload your first invoice.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
