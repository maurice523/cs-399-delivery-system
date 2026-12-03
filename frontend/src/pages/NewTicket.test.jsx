// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { USERS, fakeServer, fill, mountApp, reply, submit, unmountAll } from './testing.js'

const OPEN_ROWS = [
  { id: 89, tracking_number: 'TRK-UV2BVW', type: 'damaged', status: 'open', waiting_on: null, outcome: null, owner: null },
  { id: 85, tracking_number: 'TRK-CW5QVV', type: 'failed_attempt', status: 'in_progress', waiting_on: null, outcome: null, owner: { id: 2, name: 'Dana Whitfield' } },
]

// POST /api/tickets: the ticket, and the case page it joined or opened.
function created({ opened, sentiment, enabled }) {
  return {
    opened_case: opened,
    ticket: {
      id: 49,
      order_id: 611,
      exception_id: 89,
      category: 'damaged',
      customer_text: 'The glass is broken.',
      created_at: '2026-12-03T18:33:56Z',
      staff: { id: 5, name: 'Lena Ortiz' },
      sentiment,
    },
    case: {
      id: 89,
      tracking_number: 'TRK-UV2BVW',
      type: 'damaged',
      status: 'open',
      waiting_on: null,
      outcome: null,
      owner: null,
      score: 56,
      customer: { id: 7, name: 'Princeton Tutoring Center', segment: 'business' },
      sentiment: { enabled },
    },
  }
}

function ticketServer(user, answer) {
  return fakeServer(user, async (method, path, body) => {
    if (path === '/api/exceptions?view=all_open') return reply({ view: 'all_open', counts: {}, rows: OPEN_ROWS, generated_at: '2026-12-03T18:30:00Z' })
    if (method === 'POST' && path === '/api/tickets') return answer(body)
    return undefined
  })
}

afterEach(unmountAll)

const field = (view, id) => view.q(`#${id}`)
const form = (view) => view.q('form.ticket-form')

describe('New ticket', () => {
  it('checks every field before sending, and focuses the first problem', async () => {
    const server = ticketServer(USERS.lena, () => reply({}, 500))
    const view = await mountApp('/tickets/new', server)
    expect(view.text('h1')).toBe('New customer ticket')
    await submit(form(view))
    expect(view.qa('.field-error').map((e) => e.textContent)).toEqual([
      'Enter the tracking number.',
      'Pick what the problem is.',
      "Paste or type the customer's words.",
    ])
    expect(document.activeElement).toBe(field(view, 'ticket-tracking'))
    expect(server.sent('POST', '/api/tickets')).toHaveLength(0)

    // fixing a field clears its error
    await fill(field(view, 'ticket-tracking'), 'TRK-1')
    expect(view.q('#ticket-tracking-error')).toBeNull()
  })

  it('says when the order already has an open case the ticket will join', async () => {
    const view = await mountApp('/tickets/new', ticketServer(USERS.lena, () => reply({}, 500)))
    await fill(field(view, 'ticket-tracking'), ' trk-cw5qvv')
    expect(view.text('.ticket-existing')).toBe('This order has an open case: Failed attempt, in progress, Dana Whitfield. The ticket will join it.')
    expect(view.q('.ticket-existing a').getAttribute('href')).toBe('/cases/85')
    await fill(field(view, 'ticket-tracking'), 'TRK-OTHER1')
    expect(view.q('.ticket-existing')).toBeNull()
  })

  it('files the ticket and links to the case it joined, with the tone', async () => {
    const sentiment = { status: 'analyzed', label: 'negative', negativity: 0.94, points: 9, scores: { negative: 0.94, neutral: 0.05, positive: 0.01 } }
    const server = ticketServer(USERS.lena, () => reply(created({ opened: false, sentiment, enabled: true }), 201))
    const view = await mountApp('/tickets/new', server)
    await fill(field(view, 'ticket-tracking'), ' trk-uv2bvw ')
    await view.click(view.q('input[name="category"][value="damaged"]'))
    await fill(field(view, 'ticket-text'), '  The glass is broken.  ')
    expect(view.text('.char-count')).toBe('20 of 2000 characters')
    await submit(form(view))

    expect(server.sent('POST', '/api/tickets').map((c) => c.body)).toEqual([
      { tracking_number: 'TRK-UV2BVW', category: 'damaged', customer_text: 'The glass is broken.' },
    ])
    expect(view.text('#ticket-result-heading')).toBe('Ticket filed. It joined the open case.')
    expect(document.activeElement).toBe(view.q('#ticket-result-heading'))
    expect(view.link('Damaged · TRK-UV2BVW').getAttribute('href')).toBe('/cases/89')
    expect(view.link('Open the case').getAttribute('href')).toBe('/cases/89')
    const facts = Object.fromEntries(view.qa('.ticket-facts > div').map((d) => [d.querySelector('dt').textContent, d.querySelector('dd').textContent]))
    expect(facts).toMatchObject({
      Customer: 'Princeton Tutoring Center',
      Status: 'Open',
      Owner: 'Unassigned',
      Score: '56 of 100',
      "Customer's tone": "Negative 94%: 9 of 10 points for the customer's tone",
    })

    await view.click(view.button('File another ticket'))
    expect(field(view, 'ticket-tracking').value).toBe('')
    expect(view.q('#ticket-result-heading')).toBeNull()
  })

  it('says when a ticket opened a new case, and when the tone was not read', async () => {
    const sentiment = { status: 'none', negativity: null, label: null, scores: null, points: 0 }
    const view = await mountApp('/tickets/new', ticketServer(USERS.jamal, () => reply(created({ opened: true, sentiment, enabled: false }), 201)))
    await fill(field(view, 'ticket-tracking'), 'TRK-UV2BVW')
    await view.click(view.q('input[name="category"][value="delay"]'))
    await fill(field(view, 'ticket-text'), 'Where is it?')
    await submit(form(view))
    expect(view.text('#ticket-result-heading')).toBe('Ticket filed. It opened a new case.')
    expect(view.text('.ticket-facts')).toContain('Not analyzed: sentiment analysis is turned off.')
  })

  it('points at the tracking number when no order has it', async () => {
    const view = await mountApp('/tickets/new', ticketServer(USERS.lena, () => reply({ detail: 'No order with tracking number TRK-NOPE00' }, 404)))
    await fill(field(view, 'ticket-tracking'), 'trk-nope00')
    await view.click(view.q('input[name="category"][value="other"]'))
    await fill(field(view, 'ticket-text'), 'Hello?')
    await submit(form(view))
    expect(view.text('#ticket-tracking-error')).toBe('No order has the tracking number TRK-NOPE00. Check it with the customer.')
    expect(field(view, 'ticket-tracking').getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(field(view, 'ticket-tracking'))
    expect(field(view, 'ticket-text').value).toBe('Hello?') // nothing lost
  })

  it('shows any other failure in a banner', async () => {
    const view = await mountApp('/tickets/new', ticketServer(USERS.lena, () => reply({ detail: 'The database is busy. Try again.' }, 503)))
    await fill(field(view, 'ticket-tracking'), 'TRK-UV2BVW')
    await view.click(view.q('input[name="category"][value="delay"]'))
    await fill(field(view, 'ticket-text'), 'Late again')
    await submit(form(view))
    expect(view.banners()).toEqual(['error: The database is busy. Try again.'])
  })

  it('is not open to dispatchers, who go back to the queue', async () => {
    const server = fakeServer(USERS.dana, async (method, path) =>
      path.startsWith('/api/exceptions') ? reply({ view: 'all_open', counts: null, rows: [], generated_at: '2026-12-03T18:30:00Z' }) : undefined,
    )
    const view = await mountApp('/tickets/new', server)
    expect(view.text('h1')).toBe('Exception queue')
  })
})
