// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { USERS, fakeServer, mountApp, reply, submit, unmountAll } from './testing.js'

const JAMAL = { id: 1, name: 'Jamal' }

const batch = (overrides = {}) => ({
  id: 9,
  filename: 'keystone-2026-12-03.csv',
  created_at: '2026-12-03T18:00:00Z',
  staff: JAMAL,
  rows_ok: 9,
  rows_failed: 0,
  events: 6,
  tickets: 3,
  ...overrides,
})

// The good sample on a fresh seed (POST /api/import/events, trimmed).
const GOOD_REPORT = {
  batch: batch(),
  rows_total: 9,
  rows_imported: 9,
  rows_rejected: 0,
  events_added: 6,
  tickets_added: 3,
  orders_completed: 1,
  cases_created: 4,
  cases_updated: 2,
  cases: [
    { exception_id: 101, order_id: 501, tracking_number: 'TRK-TUXK3S', type: 'damaged', type_label: 'Damaged', status: 'open', created: true, lines: [2, 3] },
    { exception_id: 55, order_id: 502, tracking_number: 'TRK-9739SC', type: 'delay', type_label: 'Delay', status: 'in_progress', created: false, lines: [9] },
  ],
  errors: [],
  sentiment: { enabled: false, analyzed: 0, failed: 0, not_analyzed: 3 },
}

const BROKEN_REPORT = {
  ...GOOD_REPORT,
  batch: batch({ id: 10, filename: 'broken.csv', rows_ok: 1, rows_failed: 2, events: 1, tickets: 0 }),
  rows_total: 3,
  rows_imported: 1,
  rows_rejected: 2,
  events_added: 1,
  tickets_added: 0,
  orders_completed: 0,
  cases_created: 0,
  cases_updated: 0,
  cases: [],
  errors: [
    { line: 2, tracking_number: 'TRK-000000', code: 'unknown_tracking_number', message: 'TRK-000000: no order has this tracking number' },
    { line: 3, tracking_number: null, code: 'missing_tracking_number', message: 'tracking_number is empty' },
  ],
}

const SEEDED = batch({ id: 2, filename: 'keystone-freight-2026-11-20.csv', rows_ok: 14, rows_failed: 1, events: 14, tickets: 0 })

function importServer({ upload = () => reply(GOOD_REPORT, 201), batches = [SEEDED], details = {} } = {}) {
  const state = { batches }
  const server = fakeServer(USERS.jamal, async (method, path, body) => {
    if (method === 'GET' && path === '/api/import/batches?limit=20') return reply({ total: state.batches.length, batches: state.batches })
    if (method === 'POST' && path === '/api/import/events') {
      const answer = upload(body)
      if (answer.status === 201) state.batches = [(await answer.json()).batch, ...state.batches]
      return answer
    }
    const detail = path.match(/^\/api\/import\/batches\/(\d+)$/)
    if (method === 'GET' && detail) return details[detail[1]] ? reply(details[detail[1]]) : reply({ detail: 'No such import' }, 404)
    return undefined
  })
  return server
}

// Pick a file in the file input, the way a person does.
async function choose(view, file) {
  const input = view.q('#import-file')
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
}

const csv = (name = 'keystone-2026-12-03.csv', text = 'tracking_number,source,event_type,occurred_at,note,ticket_category\n') =>
  new File([text], name, { type: 'text/csv' })

afterEach(unmountAll)

describe('Import page', () => {
  it('is in the manager nav and explains the file', async () => {
    const view = await mountApp('/import', importServer())
    expect(view.text('h1')).toBe('Import carrier events and tickets')
    expect(view.q('.topnav a[aria-current="page"]').textContent).toBe('Import')
    const columns = view.qa('.import-columns dt').map((dt) => dt.textContent)
    expect(columns).toEqual(['tracking_number', 'source', 'event_type', 'occurred_at', 'note', 'ticket_category'])
    expect(view.link('a good file').getAttribute('href')).toBe('/api/import/samples/good')
    expect(view.link('a broken one').getAttribute('href')).toBe('/api/import/samples/broken')
    expect(view.button('Import').disabled).toBe(true)
  })

  it('uploads the chosen file as a form and shows the report with links to the cases', async () => {
    const server = importServer()
    const view = await mountApp('/import', server)
    await choose(view, csv())
    expect(view.text('.drop-title')).toBe('keystone-2026-12-03.csv')
    await submit(view.q('.import-upload form'))

    const [sent] = server.sent('POST', '/api/import/events')
    expect(sent.body).toBeInstanceOf(FormData)
    expect(sent.body.get('file').name).toBe('keystone-2026-12-03.csv')

    expect(view.text('#report-heading')).toBe('Imported keystone-2026-12-03.csv')
    expect(document.activeElement).toBe(view.q('#report-heading'))
    expect(view.text('.import-headline')).toBe('All 9 rows imported.')
    expect(view.qa('.import-counts div').map((d) => `${d.querySelector('dt').textContent}: ${d.querySelector('dd').textContent}`)).toEqual([
      'Rows imported: 9',
      'Rows turned down: 0',
      'Carrier events: 6',
      'Tickets: 3',
      'Cases opened: 4',
      'Cases updated: 2',
      'Orders delivered: 1',
    ])
    const cases = view.qa('.import-cases li')
    expect(cases.map((li) => li.querySelector('a').getAttribute('href'))).toEqual(['/cases/101', '/cases/55'])
    expect(cases[0].textContent).toBe('Damaged · TRK-TUXK3SOpenOpened by this import · Lines 2 and 3')
    expect(cases[1].textContent).toBe('Delay · TRK-9739SCIn progressAdded to the open case · Line 9')
    expect(view.text('.import-sentiment')).toMatch(/^Sentiment analysis is turned off/)

    // the history picks it up
    expect(view.qa('.import-history tbody th').map((th) => th.textContent)).toEqual(['keystone-2026-12-03.csv', 'keystone-freight-2026-11-20.csv'])
    expect(view.button('Import').disabled).toBe(true) // the file was used
  })

  it('lists the rows it turned down with their line, tracking number, code and reason', async () => {
    const view = await mountApp('/import', importServer({ upload: () => reply(BROKEN_REPORT, 201) }))
    await choose(view, csv('broken.csv'))
    await submit(view.q('.import-upload form'))
    expect(view.text('.import-headline')).toBe('1 of 3 rows imported, 2 turned down.')
    const rows = view.qa('.import-report .import-errors tbody tr').map((tr) => [...tr.cells].map((td) => td.textContent))
    expect(rows).toEqual([
      ['2', 'TRK-000000', 'Unknown tracking number', 'TRK-000000: no order has this tracking number'],
      ['3', 'none', 'No tracking number', 'tracking_number is empty'],
    ])
    expect(view.q('.import-cases')).toBeNull()
  })

  it('shows a whole-file error clearly and saves nothing', async () => {
    const view = await mountApp('/import', importServer({ upload: () => reply({ detail: 'The header is missing the column occurred_at' }, 422) }))
    await choose(view, csv('bad-header.csv'))
    await submit(view.q('.import-upload form'))
    expect(view.banners()).toEqual([
      'error: Nothing was imported. The header is missing the column occurred_at. Fix the file and upload it again.',
    ])
    expect(view.q('.import-report')).toBeNull()
    expect(view.text('.drop-title')).toBe('bad-header.csv') // still chosen, to try again
  })

  it('checks size and type before uploading', async () => {
    const server = importServer()
    const view = await mountApp('/import', server)
    await choose(view, new File(['x'], 'photo.png', { type: 'image/png' }))
    await submit(view.q('.import-upload form'))
    expect(view.banners()).toEqual(["error: photo.png isn't a CSV file. Choose a .csv file."])
    await choose(view, csv('huge.csv', 'x'.repeat(300 * 1024)))
    expect(view.banners()).toEqual([])
    await submit(view.q('.import-upload form'))
    expect(view.banners()).toEqual(['error: huge.csv is 300 KB: the most one import takes is 256 KB. Split it into smaller files.'])
    expect(server.sent('POST', '/api/import/events')).toHaveLength(0)
  })

  it('opens a past import with its errors, events and tickets', async () => {
    const detail = {
      ...batch({ id: 10, filename: 'broken.csv', rows_ok: 1, rows_failed: 1, events: 1, tickets: 1 }),
      errors: [{ line: 2, tracking_number: 'TRK-000000', code: 'already_imported', message: 'This event is already stored' }],
      imported_events: [
        { id: 70, order_id: 501, tracking_number: 'TRK-TUXK3S', event_type: 'damaged', label: 'Damaged in transit', occurred_at: '2026-12-03T17:00:00Z', note: 'Cartons crushed' },
      ],
      imported_tickets: [
        {
          id: 12,
          order_id: 502,
          tracking_number: 'TRK-9739SC',
          exception_id: 55,
          category: 'delay',
          customer_text: 'Fourth call today.',
          created_at: '2026-12-03T17:10:00Z',
          sentiment_status: 'none',
        },
      ],
    }
    const view = await mountApp('/import?batch=10', importServer({ details: { 10: detail } }))
    expect(view.text('#detail-heading')).toBe('broken.csv')
    const card = view.q('.import-detail')
    expect([...card.querySelector('.import-errors tbody tr').cells].map((td) => td.textContent)).toEqual([
      '2',
      'TRK-000000',
      'Already imported',
      'This event is already stored',
    ])
    expect(card.textContent).toContain('Damaged in transit')
    expect(card.textContent).toContain('Cartons crushed')
    const ticket = [...card.querySelectorAll('tbody tr')].at(-1)
    expect(ticket.querySelector('a').getAttribute('href')).toBe('/cases/55')
    expect(ticket.textContent).toContain('Fourth call today.')
    expect(ticket.textContent).toContain('Not analyzed')
    expect(view.link('Close').getAttribute('href')).toBe('/import')
  })

  it('says a seeded import has no kept errors', async () => {
    const detail = { ...SEEDED, errors: null, imported_events: [], imported_tickets: [] }
    const view = await mountApp('/import?batch=2', importServer({ details: { 2: detail } }))
    expect(view.q('.import-detail').textContent).toContain(
      "1 row was turned down, but this import is older than the error list, so the rows aren't shown.",
    )
    expect(view.q('.import-history tr[aria-current="true"] th').textContent).toBe('keystone-freight-2026-11-20.csv')
  })

  it('opens an import from the history, and says when one does not exist', async () => {
    const view = await mountApp('/import', importServer({ details: {} }))
    expect(view.q('.import-detail')).toBeNull()
    await view.click(view.link('keystone-freight-2026-11-20.csv'))
    expect(view.banners()).toEqual(['error: There is no import #2.'])
  })

  it('is for the manager only', async () => {
    const server = fakeServer(USERS.dana, async (method, path) => (path.startsWith('/api/exceptions') ? reply({ view: 'all_open', counts: null, rows: [], generated_at: '2026-12-03T18:00:00Z' }) : undefined))
    const view = await mountApp('/import', server)
    expect(view.text('h1')).toBe('Exception queue')
    expect(server.sent('GET', '/api/import/batches?limit=20')).toHaveLength(0)
  })
})
