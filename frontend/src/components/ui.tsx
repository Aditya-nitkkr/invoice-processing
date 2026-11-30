import clsx from 'clsx'

export function StateBadge({ state }: { state: string }) {
  const cls = {
    APPROVED: 'badge-approve',
    REJECTED: 'badge-reject',
    NEEDS_REVIEW: 'badge-review',
    FAILED: 'badge-failed',
  }[state] ?? 'badge-processing'
  return <span className={cls}>{state.replace('_', ' ')}</span>
}

export function DecisionBadge({ outcome }: { outcome: string }) {
  const cls = {
    APPROVE: 'badge-approve',
    REJECT: 'badge-reject',
    MANUAL_REVIEW: 'badge-review',
  }[outcome] ?? 'badge-processing'
  return <span className={clsx(cls, 'text-sm font-semibold px-3 py-1')}>{outcome}</span>
}

export function RuleBadge({ status }: { status: string }) {
  const cls = {
    PASS: 'badge-approve',
    FAIL: 'badge-reject',
    WARNING: 'badge-review',
    SKIPPED: 'badge-failed',
  }[status] ?? 'badge-processing'
  return <span className={cls}>{status}</span>
}

export function Card({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={clsx('bg-white rounded-xl border border-gray-200 shadow-sm', className)}>
      {children}
    </div>
  )
}

export function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h2 className="text-base font-semibold text-gray-900 mb-3">{children}</h2>
}

export function NullValue() {
  return <span className="text-red-400 italic text-xs">null — not found</span>
}

export function FieldRow({ label, value, isNull = false }: { label: string; value?: unknown; isNull?: boolean }) {
  const display = value === null || value === undefined || isNull
  return (
    <div className="flex items-start py-1.5 border-b border-gray-50 last:border-0">
      <dt className="w-44 text-xs text-gray-500 font-medium flex-shrink-0">{label}</dt>
      <dd className="text-sm text-gray-900 flex-1">
        {display ? <NullValue /> : String(value)}
      </dd>
    </div>
  )
}
