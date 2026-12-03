import { describe, expect, it } from 'vitest'
import { homePath, isStaff, navFor, roleLabel } from './roles.js'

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

describe('navFor', () => {
  const labels = (role) => navFor(role).map((item) => item.label)

  it('gives each role its pages, in order', () => {
    expect(labels('manager')).toEqual(['Queue', 'New ticket', 'Dashboard', 'Import', 'Orders'])
    expect(labels('dispatcher')).toEqual(['Queue'])
    expect(labels('customer_service')).toEqual(['Queue', 'New ticket'])
    expect(labels('driver')).toEqual([])
  })

  it('links each page by its path', () => {
    expect(navFor('manager').map((item) => item.to)).toEqual(['/queue', '/tickets/new', '/dashboard', '/import', '/orders'])
  })
})
