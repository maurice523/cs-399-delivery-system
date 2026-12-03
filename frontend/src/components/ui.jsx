export const STATUS_LABELS = {
  pending: 'Pending',
  assigned: 'Assigned',
  'out-for-delivery': 'Out for delivery',
  completed: 'Completed',
  'under-review': 'Under review',
}
export const STATUSES = Object.keys(STATUS_LABELS)

export function StatusTag({ status, children }) {
  return (
    <span className="tag" data-status={status}>
      <span className="tag-dot" aria-hidden="true" />
      {children ?? STATUS_LABELS[status]}
    </span>
  )
}

// One square per order slot: out for delivery first, then assigned, then empty.
export function Pips({ max, assigned = 0, out = 0 }) {
  const label = out ? `${out} of ${max} orders out for delivery` : `${assigned} of ${max} orders assigned`
  return (
    <span className="pips" role="img" aria-label={label}>
      {Array.from({ length: max }, (_, i) => (
        <span key={i} className="pip" data-fill={i < out ? 'out' : i < out + assigned ? 'assigned' : 'empty'} />
      ))}
    </span>
  )
}

// kind: error | ok | warn | info. Pass `ref` with focusable to move focus to it (e.g. a conflict).
export function Banner({ kind = 'error', children, ref, focusable = false }) {
  return (
    <div
      className="banner"
      data-kind={kind}
      role={kind === 'error' || kind === 'warn' ? 'alert' : 'status'}
      ref={ref}
      tabIndex={focusable ? -1 : undefined}
    >
      {children}
    </div>
  )
}

export function Empty({ children }) {
  return <p className="empty">{children}</p>
}

export function formatWhen(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  const time = date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  if (date.toDateString() === new Date().toDateString()) return time
  return `${date.toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${time}`
}
