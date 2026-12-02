import { describe, expect, it } from 'vitest'
import { homePath, isStaff, roleLabel } from './roles.js'

describe('homePath', () => {
  it('sends every staff role to the exception queue', () => {
    for (const role of ['manager', 'dispatcher', 'customer_service']) {
      expect(homePath({ role })).toBe('/queue')
    }
  })

  it('sends drivers to the driver app', () => {
    expect(homePath({ role: 'driver' })).toBe('/driver')
  })

  it('sends a signed-out visitor to the login page', () => {
    expect(homePath(null)).toBe('/login')
  })

  it('has no page for an unknown role, rather than a redirect that could loop', () => {
    expect(homePath({ role: 'carrier' })).toBeNull()
  })
})

describe('roles', () => {
  it('names each role in words', () => {
    expect(roleLabel('manager')).toBe('Manager')
    expect(roleLabel('dispatcher')).toBe('Dispatcher')
    expect(roleLabel('customer_service')).toBe('Customer service')
    expect(roleLabel('driver')).toBe('Driver')
  })

  it('counts managers, dispatchers and customer service as staff, not drivers', () => {
    expect(isStaff({ role: 'customer_service' })).toBe(true)
    expect(isStaff({ role: 'driver' })).toBe(false)
    expect(isStaff(null)).toBe(false)
  })
})
