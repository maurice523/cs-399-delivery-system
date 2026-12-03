import { describe, expect, it } from 'vitest'
import { actorText, lastChangeBy, sourceText, statusChangeText } from './timeline.js'

describe('actorText', () => {
  it('names staff with their role', () => {
    expect(actorText({ kind: 'staff', name: 'Dana Whitfield', role: 'dispatcher' })).toBe('Dana Whitfield · Dispatcher')
    expect(actorText({ kind: 'staff', name: 'Lena Ortiz', role: 'customer_service' })).toBe('Lena Ortiz · Customer service')
    expect(actorText({ kind: 'staff', name: 'Someone', role: null })).toBe('Someone')
  })

  it('names carriers, drivers, the system and imports by kind', () => {
    expect(actorText({ kind: 'carrier', name: 'Keystone Freight' })).toBe('Keystone Freight · Carrier')
    expect(actorText({ kind: 'driver', name: 'Ravi Patel' })).toBe('Ravi Patel · Driver')
    expect(actorText({ kind: 'system', name: 'RouteWise' })).toBe('RouteWise · Automatic')
    expect(actorText({ kind: 'import', name: 'Jamal' })).toBe('Jamal · CSV import')
  })

  it('does not repeat a name that is only the kind', () => {
    expect(actorText({ kind: 'driver', name: 'Driver' })).toBe('Driver')
  })

  it('shows other actors by name, and nothing for none', () => {
    expect(actorText({ kind: 'store', name: 'Store website' })).toBe('Store website')
    expect(actorText(null)).toBe('')
  })
})

describe('sourceText', () => {
  it('names the system that reported a shipment event', () => {
    expect(sourceText({ source: 'event', origin: 'carrier_portal', actor: { name: 'Keystone Freight' } })).toBe('Carrier portal')
  })

  it('names the source of other entries', () => {
    expect(sourceText({ source: 'ticket', origin: null, actor: { name: 'Lena Ortiz' } })).toBe('Customer ticket')
    expect(sourceText({ source: 'action', origin: null, actor: { name: 'Dana' } })).toBe('Case history')
  })

  it('says nothing when the actor already says it', () => {
    expect(sourceText({ source: 'event', origin: 'store', actor: { name: 'Store website' } })).toBeNull()
  })
})

describe('statusChangeText', () => {
  it('shows from and to, or only to, or nothing', () => {
    expect(statusChangeText({ from_status: 'open', to_status: 'in_progress' })).toBe('Open → In progress')
    expect(statusChangeText({ from_status: null, to_status: 'open' })).toBe('Open')
    expect(statusChangeText({ from_status: null, to_status: null })).toBeNull()
  })
})

describe('lastChangeBy', () => {
  it('finds who made the newest case change, skipping shipment events', () => {
    const timeline = [
      { source: 'action', actor: { name: 'RouteWise' } },
      { source: 'action', actor: { name: 'Dana Whitfield' } },
      { source: 'event', actor: { name: 'Keystone Freight' } },
    ]
    expect(lastChangeBy(timeline)).toBe('Dana Whitfield')
    expect(lastChangeBy([...timeline, { source: 'ticket', actor: { name: 'Lena Ortiz' } }])).toBe('Lena Ortiz')
  })

  it('knows nobody on an empty timeline', () => {
    expect(lastChangeBy([])).toBeNull()
    expect(lastChangeBy(undefined)).toBeNull()
  })
})
