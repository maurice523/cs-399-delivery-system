// Who sees what. The backend checks every role again; this only decides which page to show.

export const ROLE_LABELS = {
  manager: 'Manager',
  dispatcher: 'Dispatcher',
  customer_service: 'Customer service',
  driver: 'Driver',
}

// Everyone who works the exception queue (not drivers).
export const STAFF_ROLES = ['manager', 'dispatcher', 'customer_service']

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
