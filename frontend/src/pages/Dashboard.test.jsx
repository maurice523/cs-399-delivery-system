// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { USERS, fakeServer, fill, mountApp, reply, unmountAll } from './testing.js'

const fleet = { id: 1, name: 'RouteWise Fleet', kind: 'company' }
const keystone = { id: 2, name: 'Keystone Freight', kind: 'contract' }
const tristate = { id: 3, name: 'Tri-State Couriers', kind: 'contract' }

const rate = (exceptions, deliveries, extra = {}) => ({
  exceptions,
  deliveries,
  rate_per_100: deliveries ? Math.round((exceptions / deliveries) * 1000) / 10 : null,
  small_sample: deliveries < 20,
  ...extra,
})

const group = (key, label, exceptions, deliveries, filter, extra = {}) => ({
  ...rate(exceptions, deliveries),
  key,
  label,
  filter,
  by_type: [{ ...rate(exceptions, deliveries), type: 'damaged', label: 'Damaged', filter: { ...filter, type: 'damaged' } }],
  carrier: null,
  route: null,
  city: null,
  state: null,
  segment: null,
  ...extra,
})

// GET /api/analytics/summary, cut down to a few rows of each part.
function summary(days) {
  return {
    generated_at: '2026-12-03T18:30:00Z',
    range: { days, from_date: days === 7 ? '2026-11-27' : '2026-11-04', to_date: '2026-12-03', time_zone: 'US Eastern' },
    totals: { ...rate(91, 616), filter: { days } },
    headline: {
      open: { value: 10, filter: { status: 'unresolved' } },
      opened_today: { value: 4, filter: { days: 1 } },
      resolved_today: { value: 3, filter: { resolved_days: 1 } },
      median_resolve_minutes: { value: 681, filter: { days, status: 'resolved' }, sample: 81 },
      open_over_8h: { value: 2, filter: { status: 'unresolved', min_age_hours: 8 } },
    },
    aging: {
      total: 10,
      buckets: [
        { key: 'under_2h', label: 'Under 2h', count: 2, filter: { status: 'unresolved', min_age_hours: 0, max_age_hours: 2 } },
        { key: 'over_24h', label: 'Over 24h', count: 0, filter: { status: 'unresolved', min_age_hours: 24 } },
      ],
    },
    causes: {
      by_type: [
        {
          ...rate(13, 616),
          type: 'damaged',
          label: 'Damaged',
          filter: { days, type: 'damaged' },
          by_carrier: [
            { ...rate(10, 163), carrier: keystone, label: keystone.name, filter: { days, type: 'damaged', carrier_id: 2 } },
            { ...rate(3, 306), carrier: fleet, label: fleet.name, filter: { days, type: 'damaged', carrier_id: 1 } },
          ],
        },
      ],
      by_carrier: [
        group('2', 'Keystone Freight', 30, 163, { days, carrier_id: 2 }, { carrier: keystone }),
        group('3', 'Tri-State Couriers', 14, 147, { days, carrier_id: 3 }, { carrier: tristate }),
      ],
      by_route: [group('PA-3', 'PA-3', 12, 100, { days, route: 'PA-3' }, { route: 'PA-3', carrier: keystone })],
      by_city: [group('Elizabeth, NJ', 'Elizabeth, NJ', 8, 48, { days, city: 'Elizabeth', state: 'NJ' })],
      by_segment: [group('key_account', 'Key account', 20, 150, { days, segment: 'key_account' }, { segment: 'key_account' })],
    },
    timing: {
      weekdays: [
        { weekday: 0, label: 'Monday' },
        { weekday: 4, label: 'Friday' },
      ],
      dayparts: [
        { key: 'morning', label: 'Morning (6–12)' },
        { key: 'afternoon', label: 'Afternoon (12–18)' },
      ],
      cells: [
        { ...rate(5, 18), type: 'missed_pickup', type_label: 'Missed pickup', carrier: tristate, weekday: 4, weekday_label: 'Friday', daypart: 'afternoon' },
        { ...rate(2, 40), type: 'delay', type_label: 'Delay', carrier: fleet, weekday: 0, weekday_label: 'Monday', daypart: 'morning' },
      ],
    },
    outcomes: {
      resolved: 81,
      unresolved: 10,
      by_outcome: [
        { outcome: 'delivered_late', label: 'Delivered late', count: 31, share: 38.3, filter: { days, status: 'resolved', outcome: 'delivered_late' } },
        { outcome: 'reshipped', label: 'Reshipped', count: 13, share: 16, filter: { days, status: 'resolved', outcome: 'reshipped' } },
      ],
      by_type: [
        {
          type: 'damaged',
          label: 'Damaged',
          exceptions: 13,
          resolved: 12,
          median_resolve_minutes: 900,
          outcomes: [{ outcome: 'reshipped', label: 'Reshipped', count: 9 }],
          filter: { days, type: 'damaged', status: 'resolved' },
        },
      ],
    },
    highlights: [
      {
        ...rate(5, 18),
        kind: 'weekday',
        dimension: 'carrier_weekday',
        key: '3:4',
        label: 'Tri-State Couriers on Fridays',
        type: 'missed_pickup',
        type_label: 'Missed pickup',
        rest: rate(4, 129),
        ratio: 9,
        filter: { days, type: 'missed_pickup', carrier_id: 3, weekday: 4 },
        peak_daypart: { key: 'afternoon', label: 'Afternoon (12–18)', count: 5 },
      },
    ],
  }
}

const ROW = {
  id: 40,
  order_id: 400,
  tracking_number: 'TRK-H5RXJG',
  order_status: 'completed',
  type: 'missed_pickup',
  status: 'resolved',
  waiting_on: null,
  owner: { id: 2, name: 'Dana Whitfield' },
  customer: { id: 9, name: 'Aisha Patel', segment: 'occasional' },
  route: { code: 'NJ-12', carrier: 'Tri-State Couriers', carrier_kind: 'contract' },
  city: 'Camden',
  state: 'NJ',
  promised_by: '2026-11-28T23:00:00Z',
  detected_at: '2026-11-28T17:00:00Z',
  detected_by: 'carrier_event',
  age_minutes: 1500,
  resolved_at: '2026-11-29T18:00:00Z',
  outcome: 'delivered_late',
  version: 4,
  score: 24,
  factors: [],
  chips: [],
  next_action: { rule: 'resolved', action: 'Nothing to do' },
}

function analyticsServer(user, { rows = [ROW] } = {}) {
  return fakeServer(user, async (method, path) => {
    const url = new URL(path, 'http://x')
    if (url.pathname === '/api/analytics/summary') return reply(summary(Number(url.searchParams.get('days'))))
    if (url.pathname === '/api/analytics/cases') {
      return reply({ generated_at: '2026-12-03T18:30:00Z', filter: {}, count: rows.length, truncated: false, rows })
    }
    if (url.pathname === '/api/exceptions') return reply({ view: 'all_open', counts: null, rows: [], generated_at: '2026-12-03T18:30:00Z' })
    return undefined
  })
}

afterEach(unmountAll)

const path = (href) => decodeURIComponent(href.replaceAll('+', ' '))

describe('Dashboard', () => {
  it('shows the headline numbers, each linking to its cases', async () => {
    const server = analyticsServer(USERS.jamal)
    const view = await mountApp('/dashboard', server)
    expect(server.sent('GET', '/api/analytics/summary?days=30')).toHaveLength(1)
    const tiles = view.qa('.stat-link').map((a) => [a.querySelector('.stat-label').textContent, a.querySelector('.stat-value').textContent, path(a.getAttribute('href'))])
    expect(tiles).toEqual([
      ['Open now', '10', '/dashboard/cases?status=unresolved&label=Open cases'],
      ['Opened today', '4', '/dashboard/cases?days=1&label=Opened today'],
      ['Resolved today', '3', '/dashboard/cases?resolved_days=1&label=Resolved today'],
      ['Median time to resolve', '11h 21m', '/dashboard/cases?days=30&status=resolved&label=Resolved cases, last 30 days'],
      ['Open over 8h', '2', '/dashboard/cases?status=unresolved&min_age_hours=8&label=Open more than 8 hours'],
    ])
    expect(view.text('.range-note')).toBe('91 cases in 616 deliveries · 14.8 per 100 · Nov 4 to Dec 3, US Eastern')
  })

  it('lists what stands out with the numbers behind it', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.jamal))
    const link = view.q('.highlight-link')
    expect(link.querySelector('.highlight-ratio').textContent).toBe('9×')
    expect(link.querySelector('.highlight-title').textContent).toBe('Missed pickup · Tri-State Couriers on Fridays')
    expect(link.querySelector('.muted').textContent).toBe(
      '27.8 per 100 (5 cases in 18 deliveries) vs 3.1 per 100 elsewhere · 5 of 5 in the afternoon (12–18) · small sample',
    )
    expect(path(link.getAttribute('href'))).toBe(
      '/dashboard/cases?days=30&type=missed_pickup&carrier_id=3&weekday=4&label=Missed pickup: Tri-State Couriers on Fridays',
    )
  })

  it('loads the 7-day range when it is picked', async () => {
    const server = analyticsServer(USERS.jamal)
    const view = await mountApp('/dashboard', server)
    const seven = view.button('Last 7 days')
    expect(seven.getAttribute('aria-pressed')).toBe('false')
    await view.click(seven)
    expect(server.sent('GET', '/api/analytics/summary?days=7')).toHaveLength(1)
    expect(view.button('Last 7 days').getAttribute('aria-pressed')).toBe('true')
    expect(view.text('.range-note')).toContain('Nov 27 to Dec 3')
  })

  it('shows recurring causes as rates per 100 deliveries, by carrier, route and the type x carrier grid', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.jamal))
    const causes = view.q('#causes-title').closest('section')
    const bars = () => [...causes.querySelectorAll('.bar-row')].map((a) => [a.querySelector('.bar-label').textContent, a.querySelector('.bar-value').textContent])
    expect(bars()).toEqual([
      ['Keystone Freight', '18.4 per 100'],
      ['Tri-State Couriers', '9.5 per 100'],
    ])
    expect(causes.querySelector('.bar-sub').textContent).toBe('30 cases in 163 deliveries · Damaged 30')

    await view.click([...causes.querySelectorAll('.segment')].find((b) => b.textContent === 'Route'))
    expect(bars()).toEqual([['PA-3', '12.0 per 100']])
    expect(causes.querySelector('.bar-sub').textContent).toBe('12 cases in 100 deliveries · Keystone Freight · Damaged 12')

    await view.click([...causes.querySelectorAll('.segment')].find((b) => b.textContent === 'Type × carrier'))
    const header = [...causes.querySelectorAll('.heat thead th')].map((th) => th.textContent)
    expect(header).toEqual(['Type', 'Keystone Freight', 'RouteWise Fleet'])
    const cells = [...causes.querySelectorAll('.heat-cell')]
    expect(cells.map((c) => c.getAttribute('aria-label'))).toEqual([
      'Damaged, Keystone Freight: 6.1 per 100, 10 cases in 163 deliveries',
      'Damaged, RouteWise Fleet: 1.0 per 100, 3 cases in 306 deliveries',
    ])
    expect(path(cells[0].getAttribute('href'))).toBe('/dashboard/cases?days=30&type=damaged&carrier_id=2&label=Damaged: Keystone Freight')
  })

  it('has a table view of every chart', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.jamal))
    const outcomes = view.q('#outcomes-title').closest('section')
    await view.click(outcomes.querySelector('.viz-head button'))
    expect(outcomes.querySelector('.viz-head button').textContent).toBe('Show chart')
    const rows = [...outcomes.querySelectorAll('.viz-table tbody tr')].map((tr) => [...tr.children].map((c) => c.textContent))
    expect(rows).toEqual([
      ['Delivered late', '38.3%', '31'],
      ['Reshipped', '16%', '13'],
    ])
    expect(outcomes.querySelector('.viz-table a').getAttribute('href')).toMatch(/^\/dashboard\/cases\?days=30&status=resolved&outcome=delivered_late/)
  })

  it('narrows the weekday grid to one type and carrier, with rates', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.jamal))
    const timing = view.q('#timing-title').closest('section')
    const friday = () => [...timing.querySelectorAll('.heat tbody tr')].find((tr) => tr.querySelector('th').textContent === 'Friday')
    expect([...friday().querySelectorAll('td')].map((td) => td.textContent)).toEqual(['·', '5'])

    await fill(view.q('#timing-pick'), 'pair:missed_pickup:3')
    const cell = friday().querySelector('a.heat-cell')
    expect(cell.getAttribute('aria-label')).toBe("Friday afternoon (12–18): 5 cases, 27.8 per 100 of that weekday's deliveries")
    expect(path(cell.getAttribute('href'))).toBe(
      "/dashboard/cases?days=30&type=missed_pickup&carrier_id=3&weekday=4&daypart=afternoon&label=Missed pickup · Tri-State Couriers: Fridays, afternoon (12–18)",
    )
    // Monday's delay is someone else's
    const monday = [...timing.querySelectorAll('.heat tbody tr')].find((tr) => tr.querySelector('th').textContent === 'Monday')
    expect(monday.querySelector('a')).toBeNull()
  })

  it('gives the weekday grid short time-of-day headers for a phone, hidden from screen readers', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.jamal))
    const timing = view.q('#timing-title').closest('section')
    const headers = [...timing.querySelectorAll('.heat thead th[data-short]')]
    expect(headers.map((th) => th.querySelector('.heat-col-long').textContent)).toEqual(['Morning (6–12)', 'Afternoon (12–18)'])
    expect(headers.map((th) => th.querySelector('.heat-col-short').textContent)).toEqual(['Morn.\n6–12', 'Aft.\n12–18'])
    expect(headers.every((th) => th.querySelector('.heat-col-short').getAttribute('aria-hidden') === 'true')).toBe(true)
  })

  it('is for the manager only', async () => {
    const view = await mountApp('/dashboard', analyticsServer(USERS.dana))
    expect(view.text('h1')).toBe('Exception queue')
  })
})

describe('Dashboard drill-down', () => {
  it('lists the cases behind a number, titled by what was clicked', async () => {
    const server = analyticsServer(USERS.jamal)
    const view = await mountApp('/dashboard/cases?days=30&type=missed_pickup&carrier_id=3&weekday=4&label=Missed+pickup%3A+Tri-State+Couriers+on+Fridays', server)
    expect(server.sent('GET', '/api/analytics/cases?days=30&type=missed_pickup&carrier_id=3&weekday=4')).toHaveLength(1)
    expect(view.text('h1')).toBe('Missed pickup: Tri-State Couriers on Fridays')
    expect(view.text('.drill-filter')).toBe('Showing: Missed pickup · Tri-State Couriers · on Fridays · detected in the last 30 days.')
    expect(view.text('.queue-sort')).toBe('1 case, newest detection first.')
    const row = view.q('tr.case-row')
    expect(row.querySelector('.case-link').getAttribute('href')).toBe('/cases/40')
    expect(row.querySelector('.c-status').textContent).toBe('Resolved: delivered late')
    expect(view.link('← Dashboard').getAttribute('href')).toBe('/dashboard?days=30')
    // a resolved case's age is how long it was open
    expect(view.qa('.queue th').map((th) => th.textContent)).toContain('Open for')
  })

  it('heads the age column "Age" when every case is still open', async () => {
    const open = { ...ROW, status: 'open', outcome: null, resolved_at: null, owner: null }
    const view = await mountApp('/dashboard/cases?status=unresolved', analyticsServer(USERS.jamal, { rows: [open] }))
    const headings = view.qa('.queue th').map((th) => th.textContent)
    expect(headings).toContain('Age')
    expect(headings).not.toContain('Open for')
  })

  it('reads the filter in words when nothing was named, and says when nothing matches', async () => {
    const view = await mountApp('/dashboard/cases?status=unresolved&min_age_hours=8&carrier_id=3', analyticsServer(USERS.jamal, { rows: [] }))
    expect(view.text('h1')).toBe('Not resolved')
    expect(view.text('.drill-filter')).toBe('Showing: not resolved · carrier #3 · open 8h or more.')
    expect(view.text('.empty')).toBe('No cases match.')
    expect(view.link('← Dashboard').getAttribute('href')).toBe('/dashboard')
  })
})
