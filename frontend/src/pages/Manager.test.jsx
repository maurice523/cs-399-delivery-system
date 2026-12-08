// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { USERS, fakeServer, mountApp, reply, unmountAll } from './testing.js'

const order = (id, extra = {}) => ({
  id,
  tracking_number: `TRK-00000${id}`,
  customer_name: `Customer ${id}`,
  customer_phone: '+1 555-0100',
  address: `${id} Main St`,
  city: 'Newark',
  package_description: 'Books',
  weight_kg: 1.5,
  status: 'pending',
  created_at: '2026-12-03T14:00:00Z',
  updated_at: '2026-12-03T14:00:00Z',
  driver_id: null,
  driver_name: null,
  last_attempt_at: null,
  last_outcome: null,
  last_failure_reason: null,
  last_attempt_driver_id: null,
  last_attempt_driver_name: null,
  ...extra,
})

const DRIVERS = [1, 2].map((id) => ({
  id,
  name: `Driver ${id}`,
  email: `driver${id}@demo.test`,
  phone: null,
  vehicle: 'Van',
  license_plate: null,
  max_orders: 3,
  assigned_count: 3,
  out_count: 0,
  on_run: false,
  state: 'full',
}))

afterEach(unmountAll)

describe('Orders board', () => {
  it('tags pending redeliveries and leaves fresh orders alone', async () => {
    const orders = [
      order(1),
      order(2, {
        last_outcome: 'failed',
        last_attempt_at: '2026-12-03T15:00:00Z',
        last_failure_reason: 'Nobody home',
        last_attempt_driver_name: 'Driver 1',
      }),
    ]
    const server = fakeServer(USERS.jamal, async (method, path) => {
      if (path === '/api/orders') return reply(orders)
      if (path === '/api/drivers') return reply(DRIVERS)
      return undefined
    })
    const view = await mountApp('/orders', server)
    const rows = view.qa('.rows .row')
    expect(rows).toHaveLength(2)
    expect(rows[0].querySelector('.row-tag')).toBeNull()
    expect(rows[1].querySelector('.row-tag').textContent).toBe('Redelivery')
    expect(rows[1].querySelector('.row-note').textContent).toMatch(
      /^Not delivered by Driver 1 at .+\. Redeliveries go to the next free driver before other pending orders\.$/,
    )
  })

  it('says only "Not delivered." when the attempt has no driver or time', async () => {
    const orders = [
      order(1, { status: 'under-review' }),
      order(2, { status: 'under-review', last_attempt_driver_name: 'Driver 2', last_failure_reason: 'Gate locked' }),
    ]
    const server = fakeServer(USERS.jamal, async (method, path) => {
      if (path === '/api/orders') return reply(orders)
      if (path === '/api/drivers') return reply(DRIVERS)
      return undefined
    })
    const view = await mountApp('/orders', server)
    const notes = view.qa('.rows .row .row-note').map((n) => n.textContent)
    expect(notes).toEqual(['Not delivered. No reason given.', 'Not delivered by Driver 2. Reason: Gate locked'])
    expect(notes.join(' ')).not.toMatch(/null|undefined| at \./)
  })
})
