// Who sees what. The backend checks every role again; this only decides which page to show.

export const ROLE_LABELS = {
  manager: 'Manager',
  dispatcher: 'Dispatcher',
  customer_service: 'Customer service',
  driver: 'Driver',
}

// Everyone who works the exception queue (not drivers).
export const STAFF_ROLES = ['manager', 'dispatcher', 'customer_service']

// Who may own, take and assign cases (constants.OWNER_ROLES); customer service adds notes only.
export const OWNER_ROLES = ['manager', 'dispatcher']

// Who files customer tickets (routers/tickets.py TICKET_ROLES); dispatchers work cases instead.
export const TICKET_ROLES = ['customer_service', 'manager']

// The top bar's links for a role, in order.
const NAV = [
  { to: '/queue', label: 'Queue', roles: STAFF_ROLES },
  { to: '/tickets/new', label: 'New ticket', roles: TICKET_ROLES },
  { to: '/dashboard', label: 'Dashboard', roles: ['manager'] },
  { to: '/import', label: 'Import', roles: ['manager'] },
  { to: '/orders', label: 'Orders', roles: ['manager'] },
]

export function navFor(role) {
  return NAV.filter((item) => item.roles.includes(role)).map(({ to, label }) => ({ to, label }))
}

export function isStaff(user) {
  return Boolean(user) && STAFF_ROLES.includes(user.role)
}

export function roleLabel(role) {
  return ROLE_LABELS[role] ?? role ?? ''
}

// The page someone lands on after signing in, or null when the app has no page for their role
// (shown as a message rather than a redirect, so an unknown role can't bounce between pages).
export function homePath(user) {
  if (!user) return '/login'
  if (isStaff(user)) return '/queue'
  if (user.role === 'driver') return '/driver'
  return null
}
