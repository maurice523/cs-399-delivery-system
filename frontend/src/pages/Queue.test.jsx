// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../App.jsx'
import { AuthProvider } from '../auth.jsx'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const factor = (key, label, points, max, extra = {}) => ({ key, label, points, max, detail: `${label} detail`, text: null, scores: null, ...extra })

const angry = factor('cs_sentiment', 'Customer: negative 94%', 9, 10, {
  text: 'Second damaged delivery this month.',
  scores: { negative: 0.9379, neutral: 0.057, positive: 0.0051 },
})

const ROWS = [
  {
    id: 75,
    order_id: 581,
    tracking_number: 'TRK-UPFUB4',
    order_status: 'completed',
    type: 'damaged',
    status: 'open',
    waiting_on: null,
    owner: null,
    customer: { id: 22, name: 'Lehigh Valley Medical Supply', segment: 'key_account' },
    route: { code: 'PA-3', carrier: 'Keystone Freight', carrier_kind: 'contract' },
    city: 'Allentown',
    state: 'PA',
    promised_by: '2026-12-01T17:00:00Z',
    detected_at: '2026-12-01T16:00:00Z',
    detected_by: 'carrier_event',
    age_minutes: 240,
    resolved_at: null,
    outcome: null,
    version: 2,
    score: 84,
    next_action: { rule: 'damaged.first', action: 'Request a reship, and send an apology update' },
    factors: [],
    chips: [factor('deadline', 'Overdue', 30, 30), factor('segment', 'Key account', 15, 15), angry],
  },
  {
    id: 80,
    order_id: 590,
    tracking_number: 'TRK-AAAAAA',
    order_status: 'assigned',
    type: 'delay',
    status: 'waiting',
    waiting_on: 'customer',
    owner: { id: 2, name: 'Dana Whitfield' },
    customer: { id: 5, name: 'Daniel Kim', segment: 'occasional' },
    route: null,
    city: 'Trenton',
    state: 'NJ',
    promised_by: '2026-12-01T23:00:00Z',
    detected_at: '2026-12-01T19:30:00Z',
    detected_by: 'past_promised_by',
    age_minutes: 30,
    resolved_at: null,
    outcome: null,
    version: 1,
    score: 21,
    factors: [],
    chips: [factor('deadline', 'Due in 3h', 19, 30)],
  },
]

// Resolved cases keep their last next_action in the API, but the queue doesn't show it.
const RESOLVED = {
  ...ROWS[0],
  id: 70,
  status: 'resolved',
  outcome: 'reshipped',
  resolved_at: '2026-12-01T19:00:00Z',
  next_action: { rule: 'resolved', action: 'Nothing to do: resolved (reshipped)' },
}

const COUNTS = { mine: 1, unassigned: 1, all_open: 2, waiting: 1, resolved_today: 3 }

function fakeServer(user) {
  return vi.fn(async (url) => {
    const path = String(url)
    let body
    if (path === '/api/auth/me') body = user
    else if (path.startsWith('/api/exceptions')) {
      const view = new URL(path, 'http://x').searchParams.get('view')
      const rows = view === 'mine' ? ROWS.filter((r) => r.owner?.id === user.id) : view === 'resolved_today' ? [RESOLVED] : ROWS
      body = { view, generated_at: '2026-12-01T20:00:00Z', counts: COUNTS, rows }
    } else return { ok: false, status: 404, json: async () => ({ detail: 'Not found' }) }
    return { ok: true, status: 200, json: async () => body }
  })
}

const mounted = []
async function mount(path, user) {
  const server = fakeServer(user)
  vi.stubGlobal('fetch', server)
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  await act(async () =>
    root.render(createElement(MemoryRouter, { initialEntries: [path] }, createElement(AuthProvider, null, createElement(App)))),
  )
  await act(async () => {}) // let the queue's first load land
  mounted.push({ root, container })
  const q = (selector) => container.querySelector(selector)
  const qa = (selector) => [...container.querySelectorAll(selector)]
  return {
    container,
    server,
    q,
    qa,
    tabs: () => qa('.view-tab').map((a) => a.textContent),
    current: () => q('.view-tab[aria-current="page"]')?.textContent,
    click: (element) => act(async () => element.click()),
  }
}

afterEach(async () => {
  while (mounted.length) {
    const { root, container } = mounted.pop()
    await act(async () => root.unmount())
    container.remove()
  }
  vi.unstubAllGlobals()
})

const dana = { role: 'dispatcher', id: 2, name: 'Dana Whitfield', email: 'dana@demo.test' }
const lena = { role: 'customer_service', id: 5, name: 'Lena Ortiz', email: 'lena@demo.test' }

describe('Exception queue', () => {
  it('is where a dispatcher lands after signing in, with their role in words', async () => {
    const view = await mount('/', dana)
    expect(view.q('h1').textContent).toBe('Exception queue')
    expect(view.q('.topbar-role').textContent).toBe('· Dispatcher')
    expect(view.qa('.topnav a').map((a) => a.textContent)).toEqual(['Queue']) // Orders is the manager's
  })

  it('shows every view with its count, All open first selected', async () => {
    const view = await mount('/queue', dana)
    expect(view.tabs()).toEqual(['Mine 1', 'Unassigned 1', 'All open 2', 'Waiting 1', 'Resolved today 3'])
    expect(view.current()).toBe('All open 2')
  })

  it('shows score, case, customer, deadline, owner, status, age and chips on each row', async () => {
    const view = await mount('/queue', dana)
    const [first, second] = view.qa('tr.case-row')
    const cell = (row, name) => row.querySelector(`.c-${name}`).textContent
    expect(cell(first, 'score')).toBe('84')
    expect(cell(first, 'case')).toBe('DamagedTRK-UPFUB4')
    expect(first.querySelector('.case-link').getAttribute('href')).toBe('/cases/75')
    expect(cell(first, 'customer')).toBe('Lehigh Valley Medical SupplyKey account · Allentown, PA')
    expect(first.querySelector('.deadline').textContent).toBe('Overdue 3h')
    expect(cell(first, 'owner')).toBe('Unassigned')
    expect(cell(first, 'status')).toBe('Open')
    expect(cell(first, 'age')).toBe('4h')
    expect([...first.querySelectorAll('.chip')].map((c) => c.textContent)).toEqual([
      'Overdue +30',
      'Key account +15',
      'Customer: negative 94% +9',
    ])
    expect(cell(second, 'owner')).toBe('Dana Whitfield')
    expect(cell(second, 'status')).toBe('Waiting on customer')
    expect(second.querySelector('.deadline').textContent).toBe('Due in 3h')
  })

  it('opens the quoted words and every score from a sentiment chip, and closes them again', async () => {
    const view = await mount('/queue', dana)
    const chip = view.q('button.chip')
    expect(chip.textContent).toBe('Customer: negative 94% +9')
    expect(chip.getAttribute('aria-expanded')).toBe('false')
    expect(view.q('.sentiment')).toBeNull()

    await view.click(chip)
    expect(chip.getAttribute('aria-expanded')).toBe('true')
    expect(view.q(`#${chip.getAttribute('aria-controls')}`)).toBe(view.q('.sentiment'))
    expect(view.q('.sentiment-quote').textContent).toBe('Second damaged delivery this month.')
    const scores = view.qa('.sentiment-scores tr').map((tr) => [tr.querySelector('th').textContent, tr.querySelector('.sentiment-pct').textContent])
    expect(scores).toEqual([
      ['negative', '94%'],
      ['neutral', '6%'],
      ['positive', '1%'],
    ])

    await view.click(chip)
    expect(view.q('.sentiment')).toBeNull()
  })

  it('loads a tab as soon as it is picked', async () => {
    const view = await mount('/queue', dana)
    await view.click(view.qa('.view-tab')[0])
    await act(async () => {})
    expect(view.server).toHaveBeenCalledWith('/api/exceptions?view=mine', expect.anything())
    expect(view.current()).toBe('Mine 1')
    expect(view.qa('tr.case-row')).toHaveLength(1)
  })

  it('has no Mine tab for customer service, who never own a case', async () => {
    const view = await mount('/queue?view=mine', lena)
    expect(view.tabs()).toEqual(['Unassigned 1', 'All open 2', 'Waiting 1', 'Resolved today 3'])
    expect(view.current()).toBe('All open 2')
    expect(view.q('.topbar-role').textContent).toBe('· Customer service')
  })

  it('gives the manager New ticket, Dashboard, Import and Orders next to the queue', async () => {
    const view = await mount('/queue', { role: 'manager', id: 1, name: 'Jamal', email: 'jamal@demo.test' })
    expect(view.qa('.topnav a').map((a) => a.textContent)).toEqual(['Queue', 'New ticket', 'Dashboard', 'Import', 'Orders'])
  })

  it('gives customer service the New ticket page, but no dashboard', async () => {
    const view = await mount('/queue', lena)
    expect(view.qa('.topnav a').map((a) => a.textContent)).toEqual(['Queue', 'New ticket'])
  })

  it('shows the next recommended step on open rows, and a dash on resolved ones', async () => {
    const view = await mount('/queue', dana)
    const [first, second] = view.qa('tr.case-row')
    expect(view.qa('thead th').map((th) => th.textContent)).toContain('Next step')
    const next = first.querySelector('.c-next .next-action')
    expect(next.textContent).toBe('Request a reship, and send an apology update')
    expect(next.getAttribute('title')).toBe('Rule: damaged.first')
    expect(second.querySelector('.c-next').textContent).toBe('–') // no next_action
  })

  it('shows no next step on a resolved case', async () => {
    const view = await mount('/queue?view=resolved_today', dana)
    const row = view.q('tr.case-row')
    expect(row.querySelector('.c-status').textContent).toBe('Resolved: reshipped')
    expect(row.querySelector('.c-next').textContent).toBe('–')
  })
})
