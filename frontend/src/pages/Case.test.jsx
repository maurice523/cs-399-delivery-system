// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { USERS, fakeServer, fill, mountApp, reply, settle, submit, unmountAll } from './testing.js'

const ALL_ACTIONS = [
  'called_customer',
  'contacted_carrier',
  'contacted_driver',
  'scheduled_redelivery',
  'requested_reship',
  'confirmed_address',
  'issued_credit',
  'note',
]
const ALL_OUTCOMES = ['redelivered', 'delivered_late', 'address_corrected', 'reshipped', 'returned_to_sender', 'credited', 'no_action_needed']

const PERMISSIONS = {
  dispatcher: {
    can_assign: true,
    can_take: false,
    can_change_type: true,
    can_reopen: false,
    statuses: ['waiting', 'resolved'],
    action_types: ALL_ACTIONS,
    outcomes: ALL_OUTCOMES,
    can_analyze: false,
    can_send_update: true,
  },
  customer_service: {
    can_assign: false,
    can_take: false,
    can_change_type: false,
    can_reopen: false,
    statuses: [],
    action_types: ['note'],
    outcomes: [],
    can_analyze: false,
    can_send_update: true,
  },
  manager_resolved: {
    can_assign: false,
    can_take: false,
    can_change_type: false,
    can_reopen: true,
    statuses: ['in_progress'],
    action_types: ['note'],
    outcomes: [],
    can_analyze: false,
    can_send_update: true,
  },
}

const actor = (kind, name, role = null) => ({ kind, id: null, name, role })
const entry = (id, at, source, title, extra = {}) => ({
  id,
  at,
  source,
  kind: id,
  title,
  note: null,
  actor: actor('system', 'RouteWise'),
  origin: null,
  from_status: null,
  to_status: null,
  imported_from: null,
  sentiment: null,
  ...extra,
})

// GET /api/exceptions/{id} order_dispatch: where the case's order stands in dispatch.
const dispatch = (state, extra = {}) => ({ state, driver: null, carrier: null, position: null, drivers: null, summary: '', message: '', ...extra })

// A damaged case in progress, owned by Dana (GET /api/exceptions/{id}, trimmed from a real seed).
function damagedCase(overrides = {}) {
  return {
    id: 83,
    order_id: 600,
    tracking_number: 'TRK-3FF5TM',
    order_status: 'completed',
    type: 'damaged',
    status: 'in_progress',
    waiting_on: null,
    waiting_since: null,
    owner: { id: 2, name: 'Dana Whitfield' },
    customer: { id: 22, name: 'Lehigh Valley Medical Supply', segment: 'key_account', phone: '+1 610-555-0187' },
    route: { code: 'PA-3', carrier: 'Keystone Freight', carrier_kind: 'contract' },
    city: 'Allentown',
    state: 'PA',
    promised_by: '2026-12-03T15:27:00Z',
    detected_at: '2026-12-03T14:27:00Z',
    detected_by: 'carrier_event',
    age_minutes: 240,
    resolved_at: null,
    outcome: null,
    version: 3,
    score: 84,
    factors: [
      { key: 'deadline', label: 'Overdue', points: 30, max: 30, detail: 'Past the deadline.', text: null, scores: null, status: null },
      { key: 'segment', label: 'Key account', points: 15, max: 15, detail: 'Key account.', text: null, scores: null, status: null },
      { key: 'driver_sentiment', label: 'Driver: no message', points: 0, max: 10, detail: 'No message.', text: null, scores: null, status: null },
      {
        key: 'cs_sentiment',
        label: 'Customer: negative 94%',
        points: 9,
        max: 10,
        detail: 'Model negativity 0.94.',
        text: 'Second damaged delivery this month.',
        scores: { negative: 0.9379, neutral: 0.057, positive: 0.0051 },
        status: 'analyzed',
      },
    ],
    chips: [],
    next_action: { rule: 'damaged.next', action: 'Resolve as reshipped once the replacement is on its way' },
    updated_at: '2026-12-03T17:00:00Z',
    order: {
      id: 600,
      tracking_number: 'TRK-3FF5TM',
      status: 'completed',
      address: '176 Hamilton Ave',
      city: 'Allentown',
      state: 'PA',
      package_description: 'Medical supplies',
      weight_kg: 10.2,
      created_at: '2026-12-02T16:27:00Z',
      promised_by: '2026-12-03T15:27:00Z',
      delivered_at: '2026-12-03T14:27:00Z',
      driver: null,
    },
    order_dispatch: dispatch('completed', { carrier: 'Keystone Freight', summary: 'delivered', message: 'Delivered by Keystone Freight.' }),
    recommendation: {
      rule: 'damaged.next',
      action: 'Resolve as reshipped once the replacement is on its way',
      why: 'The first step for a damaged case is done.',
      customer_update: false,
      prefill: { action_type: 'note', note: 'Replacement shipped.', status: 'resolved', outcome: 'reshipped', waiting_on: null },
      alternatives: [
        {
          action: 'Issue a credit',
          prefill: { action_type: 'issued_credit', note: 'Credit issued.', status: 'resolved', outcome: 'credited', waiting_on: null },
        },
      ],
    },
    timeline: [
      entry('event:1', '2026-12-02T16:27:00Z', 'event', 'Order placed', { actor: actor('store', 'Store website'), origin: 'store' }),
      entry('event:2', '2026-12-03T14:27:00Z', 'event', 'Damaged in transit', {
        actor: actor('carrier', 'Keystone Freight'),
        origin: 'carrier_portal',
        note: 'Carton crushed',
        imported_from: 'keystone-freight-2026-12-03.csv',
      }),
      entry('event:3', '2026-12-03T14:30:00Z', 'event', 'Not delivered', { actor: actor('driver', 'Driver'), origin: 'driver_app' }),
      entry('action:1', '2026-12-03T14:27:00Z', 'action', 'Case opened', { to_status: 'open', note: 'Opened by rule carrier_event' }),
      entry('ticket:1', '2026-12-03T16:27:00Z', 'ticket', 'Customer ticket: damaged', {
        actor: actor('staff', 'Lena Ortiz', 'customer_service'),
        note: 'Second damaged delivery this month.',
        sentiment: { status: 'analyzed', label: 'negative', negativity: 0.94, points: 9, scores: { negative: 0.9379, neutral: 0.057, positive: 0.0051 } },
      }),
      entry('action:2', '2026-12-03T17:00:00Z', 'action', 'Requested a reship', {
        actor: actor('staff', 'Dana Whitfield', 'dispatcher'),
        from_status: 'open',
        to_status: 'in_progress',
        note: 'Replacement requested.',
      }),
    ],
    other_cases: [],
    permissions: PERMISSIONS.dispatcher,
    sentiment: { enabled: true, driver: 'none', customer: 'analyzed', tickets: { analyzed: 1, failed: 0, none: 0 } },
    generated_at: '2026-12-03T18:00:00Z',
    ...overrides,
  }
}

const STAFF = [
  { id: 1, name: 'Jamal', role: 'manager', open_cases: 0 },
  { id: 2, name: 'Dana Whitfield', role: 'dispatcher', open_cases: 2 },
  { id: 3, name: 'Marcus Lee', role: 'dispatcher', open_cases: 2 },
]

const CONFLICT = {
  detail: 'Marcus Lee updated this case 12s ago. Reload to see it.',
  code: 'version_conflict',
  conflict: {
    exception_id: 83,
    your_version: 3,
    current_version: 4,
    updated_at: '2026-12-03T18:00:10Z',
    seconds_ago: 12,
    updated_by: { kind: 'staff', id: 3, name: 'Marcus Lee', role: 'dispatcher' },
    last_action: { action_type: 'called_customer', note: 'Left a voicemail.' },
  },
}

// GET .../draft: the template filled in from the case as it is now.
function draftFor(current) {
  return {
    exception_id: current.id,
    version: current.version,
    template_key: `${current.type}.${current.status}`,
    body: `Hello ${current.customer.name} team, your order ${current.tracking_number} (version ${current.version}). — Dana, RouteWise Distribution`,
    fields: {},
    max_length: 1000,
    generated_at: current.generated_at,
  }
}

// A backend holding one case. `onAction(body, current)` may return a reply to override the default
// (apply the write: resolve, wait, reopen or just log, bumping the version).
function caseServer(user, initial, { onAction } = {}) {
  const state = { case: initial }
  const server = fakeServer(user, async (method, path, body) => {
    if (path === '/api/staff?can_own=true') return reply(STAFF)
    if (method === 'GET' && path === `/api/exceptions/${state.case.id}`) return reply(state.case)
    if (method === 'POST' && path === `/api/exceptions/${state.case.id}/actions`) {
      const override = onAction?.(body, state.case)
      if (override) return override
      if (body.version !== state.case.version) return reply(CONFLICT, 409)
      const status = body.status ?? state.case.status
      state.case = {
        ...state.case,
        version: state.case.version + 1,
        status,
        outcome: status === 'resolved' ? body.outcome : null,
        waiting_on: status === 'waiting' ? body.waiting_on : null,
        timeline: [...state.case.timeline, entry(`action:${state.case.version + 10}`, '2026-12-03T18:01:00Z', 'action', 'Note', { actor: actor('staff', user.name, user.role), note: body.note })],
        generated_at: '2026-12-03T18:01:00Z',
      }
      return reply(state.case)
    }
    if (method === 'GET' && path === `/api/exceptions/${state.case.id}/draft`) {
      return reply(draftFor(state.case))
    }
    if (method === 'POST' && path === `/api/exceptions/${state.case.id}/messages`) {
      if (body.version !== state.case.version) return reply(CONFLICT, 409)
      const message = { id: 7, exception_id: state.case.id, body: body.body, created_at: '2026-12-03T18:02:00Z', staff: { id: user.id, name: user.name } }
      state.case = {
        ...state.case,
        version: state.case.version + 1,
        timeline: [
          ...state.case.timeline,
          entry('message:7', '2026-12-03T18:02:00Z', 'message', 'Customer update sent', { actor: actor('staff', user.name, user.role), note: body.body }),
        ],
        generated_at: '2026-12-03T18:02:00Z',
      }
      return reply({ message, case: state.case }, 201)
    }
    if (method === 'POST' && path === `/api/exceptions/${state.case.id}/assign`) {
      if (body.version !== state.case.version) return reply(CONFLICT, 409)
      const owner = STAFF.find((s) => s.id === body.owner_id)
      state.case = { ...state.case, version: state.case.version + 1, owner: { id: owner.id, name: owner.name } }
      return reply(state.case)
    }
    return undefined
  })
  server.state = state
  return server
}

afterEach(async () => {
  vi.useRealTimers()
  await unmountAll()
})

const form = (view) => view.q('form.action-form')
const statusRadio = (view, value) => view.q(`input[name="status"][value="${value}"]`)

describe('Case page', () => {
  it('shows the header, why the case ranks, the recommendation and the timeline', async () => {
    const view = await mountApp('/cases/83', caseServer(USERS.dana, damagedCase()))
    expect(view.text('h1')).toBe('Damaged TRK-3FF5TM')
    expect(view.text('.case-score .score')).toBe('84')
    expect(view.text('.case-customer')).toBe('Lehigh Valley Medical Supply · Key account · +1 610-555-0187')
    expect(view.text('.queue-updated')).toMatch(/^Version 3 · updated/)

    // only factors that add points (or carry a sentiment status) are chips
    expect(view.qa('.case-main .chip').map((c) => c.textContent)).toEqual(['Overdue +30', 'Key account +15', 'Customer: negative 94% +9'])
    expect(view.text('.card-sub')).toBe('30 + 15 + 9 = 84 of 100')

    expect(view.text('.rec-action')).toBe('Resolve as reshipped once the replacement is on its way')
    expect(view.text('.rec-rule')).toBe('Rule: damaged.next')

    const entries = view.qa('.tl-entry')
    expect(entries).toHaveLength(6)
    const meta = entries.map((e) => e.querySelector('.tl-meta').textContent.replace(/^.*? · /, ''))
    expect(meta[1]).toBe('Keystone Freight · Carrier · Carrier portal · from keystone-freight-2026-12-03.csv')
    expect(meta[2]).toBe('Driver · Driver app') // not "Driver · Driver · Driver app"
    expect(entries[4].querySelector('.tl-quote').textContent).toBe('Second damaged delivery this month.')
    expect(entries[4].querySelector('.tl-tone').textContent).toBe("Tone: Negative 94%: 9 of 10 points for the customer's tone")
    expect(entries[5].querySelector('.tl-change').textContent).toBe(' · Open → In progress')
  })

  it('fills in the form from the recommendation without sending anything', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Fill in the form'))
    expect(view.q('#action-type').value).toBe('note')
    expect(statusRadio(view, 'resolved').checked).toBe(true)
    expect(view.q('#action-outcome').value).toBe('reshipped')
    expect(view.q('#action-note').value).toBe('Replacement shipped.')
    expect(view.button('Resolve case')).not.toBeNull()
    expect(server.sent('POST', '/api/exceptions/83/actions')).toHaveLength(0)

    // the alternative fills in its own action
    await view.click(view.button('Fill in'))
    expect(view.q('#action-type').value).toBe('issued_credit')
    expect(view.q('#action-outcome').value).toBe('credited')
    expect(view.button('Log and resolve')).not.toBeNull()
  })

  it('resolves a case end to end, asking for the outcome first', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'requested_reship')
    await view.click(statusRadio(view, 'resolved'))
    await submit(form(view))

    // nothing sent until the outcome is picked; the error is announced on the field and focused
    expect(server.sent('POST', '/api/exceptions/83/actions')).toHaveLength(0)
    expect(view.text('#action-outcome-error')).toBe('Pick how the case was resolved.')
    expect(view.q('#action-outcome').getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(view.q('#action-outcome'))

    await fill(view.q('#action-outcome'), 'reshipped')
    await fill(view.q('#action-note'), '  Replacement left the warehouse.  ')
    expect(view.q('#action-outcome-error')).toBeNull()
    await submit(form(view))

    expect(server.sent('POST', '/api/exceptions/83/actions').map((c) => c.body)).toEqual([
      { action_type: 'requested_reship', note: 'Replacement left the warehouse.', status: 'resolved', outcome: 'reshipped', waiting_on: null, version: 3 },
    ])
    expect(view.banners()).toContain('ok: Case resolved: reshipped.')
    expect(view.text('.case-facts .tag')).toBe('Resolved: reshipped')
    expect(view.text('.queue-updated')).toMatch(/^Version 4/)
    expect(view.q('#action-note').value).toBe('') // the form starts over
  })

  it('asks who a waiting case waits on', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'called_customer')
    await view.click(statusRadio(view, 'waiting'))
    await submit(form(view))
    expect(view.text('#action-waiting-customer-error')).toBe('Pick who the case is waiting on.')
    await view.click(view.q('input[name="waiting_on"][value="customer"]'))
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body).toMatchObject({ status: 'waiting', waiting_on: 'customer', outcome: null })
    expect(view.banners()).toContain('ok: Saved. The case is waiting on the customer.')
  })

  it('shows who changed the case on a 409, keeps the input, and sends it again after Reload', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'called_customer')
    await fill(view.q('#action-note'), 'Customer wants a call back after 5.')

    // Marcus changes the case before Dana submits
    server.state.case = { ...server.state.case, version: 4, owner: { id: 3, name: 'Marcus Lee' }, generated_at: '2026-12-03T18:00:20Z' }
    await submit(form(view))

    expect(view.banners()).toEqual(['warn: Not saved. Marcus Lee updated this case 12s ago. Reload to see it. Your input is kept.Reload'])
    expect(document.activeElement).toBe(view.q('.banner[data-kind="warn"]'))
    expect(view.q('#action-note').value).toBe('Customer wants a call back after 5.')
    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body.version).toBe(3)

    await view.click(view.button('Reload'))
    expect(view.banners()).toEqual(['info: Reloaded version 4. Your input is still in the form. Check it against the changes, then submit.'])
    expect(view.text('.case-facts div:nth-child(2) dd')).toBe('Marcus Lee')
    expect(view.q('#action-note').value).toBe('Customer wants a call back after 5.')
    expect(view.q('#action-type').value).toBe('called_customer')

    await submit(form(view))
    const sent = server.sent('POST', '/api/exceptions/83/actions')
    expect(sent).toHaveLength(2)
    expect(sent[1].body).toMatchObject({ action_type: 'called_customer', note: 'Customer wants a call back after 5.', version: 4 })
    expect(view.banners()).toEqual(['ok: Logged: called the customer.'])
  })

  it('clears choices a reload no longer allows, and says which', async () => {
    const server = caseServer(USERS.jamal, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'requested_reship')
    await view.click(statusRadio(view, 'resolved'))
    await fill(view.q('#action-outcome'), 'reshipped')
    await fill(view.q('#action-note'), 'Reship booked.')

    // someone else resolved it meanwhile: only notes (and reopening) are left
    server.state.case = { ...server.state.case, version: 4, status: 'resolved', outcome: 'credited', permissions: PERMISSIONS.manager_resolved }
    await submit(form(view))
    await view.click(view.button('Reload'))
    expect(view.banners()[0]).toBe(
      'info: Reloaded version 4. Your input is still in the form. "Requested a reship" and the status change no longer applied, so they were cleared. Check it against the changes, then submit.',
    )
    expect(view.q('#action-note').value).toBe('Reship booked.')
    expect(statusRadio(view, '').checked).toBe(true)
  })

  it('warns about a newer version while someone is typing', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] })
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-note'), 'Half-written note')

    server.state.case = {
      ...server.state.case,
      version: 4,
      generated_at: '2026-12-03T18:00:03Z',
      timeline: [...server.state.case.timeline, entry('action:9', '2026-12-03T18:00:02Z', 'action', 'Assigned', { actor: actor('staff', 'Marcus Lee', 'dispatcher') })],
    }
    await act(async () => vi.advanceTimersByTime(3000)) // the 3-second poll
    await settle()

    expect(view.banners()).toEqual([
      'info: Marcus Lee changed this case while you were typing (version 3 → 4). Your input is kept. Reload to send it against the latest version.Reload',
    ])
    expect(view.q('#action-note').value).toBe('Half-written note')

    await view.click(view.button('Reload'))
    expect(view.banners()[0]).toMatch(/^info: Reloaded version 4/)
    await fill(view.q('#action-type'), 'note')
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body).toMatchObject({ note: 'Half-written note', version: 4 })
  })

  it('follows the page version while the form is untouched', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] })
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    server.state.case = { ...server.state.case, version: 5, generated_at: '2026-12-03T18:00:03Z' }
    await act(async () => vi.advanceTimersByTime(3000))
    await settle()
    expect(view.banners()).toEqual([])
    expect(view.text('.queue-updated')).toMatch(/^Version 5/)
  })

  it('gives customer service a note box and nothing else', async () => {
    const server = caseServer(USERS.lena, damagedCase({ permissions: PERMISSIONS.customer_service }))
    const view = await mountApp('/cases/83', server)
    expect(view.text('#action-heading')).toBe('Add a note')
    expect(view.q('#action-type')).toBeNull()
    expect(view.q('input[name="status"]')).toBeNull()
    expect(view.q('#owner-heading')).toBeNull()
    expect(view.button('Take case')).toBeNull()
    // the recommendation is shown, but a CS note can't claim the reship or the credit
    expect(view.text('.rec-action')).toBe('Resolve as reshipped once the replacement is on its way')
    expect(view.text('.rec-alts li')).toBe('Issue a credit')
    expect(view.button('Fill in')).toBeNull()
    // no staff list is fetched for someone who can't assign
    expect(server.sent('GET', '/api/staff?can_own=true')).toHaveLength(0)

    await submit(form(view))
    expect(view.text('#action-note-error')).toBe('Write the note.')
    await fill(view.q('#action-note'), 'Customer called again.')
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions').map((c) => c.body)).toEqual([
      { action_type: 'note', note: 'Customer called again.', status: null, outcome: null, waiting_on: null, version: 3 },
    ])
    expect(view.banners()).toEqual(['ok: Note added.'])
  })

  it('lets customer service fill in a recommendation that is only a note', async () => {
    const rec = {
      rule: 'other.first',
      action: 'Review the timeline and add a note',
      why: 'No rule covers this case.',
      customer_update: false,
      prefill: { action_type: 'note', note: 'Reviewed.', status: 'in_progress', outcome: null, waiting_on: null },
      alternatives: [],
    }
    const view = await mountApp('/cases/83', caseServer(USERS.lena, damagedCase({ status: 'open', permissions: PERMISSIONS.customer_service, recommendation: rec })))
    await view.click(view.button('Fill in the form'))
    expect(view.q('#action-note').value).toBe('Reviewed.')
    expect(view.banners()).toEqual([
      'info: Filled in "Review the timeline and add a note". You can\'t change the status on this case, so that part was left out.',
    ])
  })

  it('analyzes failed words again on request', async () => {
    const failed = damagedCase({
      permissions: { ...PERMISSIONS.dispatcher, can_analyze: true },
      factors: damagedCase().factors.map((f) =>
        f.key === 'cs_sentiment' ? { ...f, label: 'Customer: not analyzed', points: 0, text: null, scores: null, status: 'failed' } : f,
      ),
    })
    const server = caseServer(USERS.dana, failed)
    const analyzed = { ...damagedCase(), generated_at: '2026-12-03T18:00:05Z' }
    const handle = server.getMockImplementation()
    server.mockImplementation(async (url, options = {}) => {
      if (String(url) === '/api/exceptions/83/analyze') {
        server.calls.push({ method: options.method, path: String(url) })
        server.state.case = analyzed
        return reply(analyzed)
      }
      return handle(url, options)
    })
    const view = await mountApp('/cases/83', server)
    expect(view.text('.analyze-row p')).toBe('Some words on this case are not analyzed yet, so they count as 0.')
    expect(view.text('.card-sub')).toBe('30 + 15 + 0 = 84 of 100')
    await view.click(view.button('Analyze again'))
    expect(server.sent('POST', '/api/exceptions/83/analyze')).toHaveLength(1)
    expect(view.banners()).toEqual(['ok: Analysis finished. The score above is up to date.'])
    expect(view.q('.analyze-row')).toBeNull()
  })

  it('takes an unowned case', async () => {
    const server = caseServer(USERS.dana, damagedCase({ owner: null, status: 'open', permissions: { ...PERMISSIONS.dispatcher, can_take: true } }))
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Take case'))
    expect(server.sent('POST', '/api/exceptions/83/assign').map((c) => c.body)).toEqual([{ owner_id: 2, version: 3 }])
    expect(view.banners()).toEqual(['ok: You own this case now.'])
  })

  it('assigns the case to someone else from the staff list', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    const options = [...view.q('#owner-picker').options].map((o) => o.textContent)
    expect(options).toEqual(['Choose a person…', 'Jamal (manager, 0 open)', 'Marcus Lee (dispatcher, 2 open)']) // not the owner
    await fill(view.q('#owner-picker'), '3')
    await submit(view.q('#owner-picker').closest('form'))
    expect(server.sent('POST', '/api/exceptions/83/assign').map((c) => c.body)).toEqual([{ owner_id: 3, version: 3 }])
    expect(view.banners()).toEqual(['ok: Assigned to Marcus Lee.'])
  })

  it('lets a manager reopen a resolved case', async () => {
    const resolved = damagedCase({
      status: 'resolved',
      outcome: 'reshipped',
      permissions: PERMISSIONS.manager_resolved,
      recommendation: { rule: 'resolved', action: 'Nothing to do: resolved (reshipped)', why: 'Closed.', customer_update: false, prefill: null, alternatives: [] },
    })
    const server = caseServer(USERS.jamal, resolved)
    const view = await mountApp('/cases/83', server)
    expect(view.text('.case-facts .tag')).toBe('Resolved: reshipped')
    expect(view.button('Fill in the form')).toBeNull()

    await view.click(view.button('Reopen…'))
    expect(statusRadio(view, 'in_progress').checked).toBe(true)
    await fill(view.q('#action-note'), 'Customer says the replacement never came.')
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body).toMatchObject({ action_type: 'note', status: 'in_progress', version: 3 })
    expect(view.banners()).toEqual(['ok: Saved. The case is in progress.'])
  })

  it('shows any other error in a banner and keeps the input', async () => {
    const server = caseServer(USERS.dana, damagedCase(), {
      onAction: () => reply({ detail: 'Nobody owns this case. Take it first.' }, 409),
    })
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'note')
    await fill(view.q('#action-note'), 'Hello')
    await submit(form(view))
    expect(view.banners()).toEqual(['error: Nobody owns this case. Take it first.'])
    expect(view.q('#action-note').value).toBe('Hello')
  })

  it('corrects the address from the served cities when confirming it', async () => {
    const CITIES = [
      { city: 'Allentown', state: 'PA', route_code: 'PA-3', carrier_name: 'Keystone Freight', carrier_kind: 'contract' },
      { city: 'Edison', state: 'NJ', route_code: 'NJ-3', carrier_name: 'RouteWise Fleet', carrier_kind: 'company' },
    ]
    const held = damagedCase({
      permissions: { ...PERMISSIONS.dispatcher, can_correct_address: true },
      order: { ...damagedCase().order, status: 'under-review', delivered_at: null },
    })
    const server = caseServer(USERS.dana, held, {
      onAction: (body, current) => {
        if (!body.address) return null
        server.state.case = {
          ...current,
          version: current.version + 1,
          route: { code: 'NJ-3', carrier: 'RouteWise Fleet', carrier_kind: 'company' },
          order: { ...current.order, address: body.address, city: body.city, state: 'NJ' },
        }
        return reply(server.state.case)
      },
    })
    const handle = server.getMockImplementation()
    server.mockImplementation(async (url, options) =>
      String(url) === '/api/cities' ? reply(CITIES) : handle(url, options),
    )
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'confirmed_address')
    const toggle = view.q('.address-toggle input')
    expect(toggle.checked).toBe(false)
    await view.click(toggle)
    // starts from the order's address; the cities come grouped by state
    expect(view.q('#action-address').value).toBe('176 Hamilton Ave')
    expect(view.q('#action-city').value).toBe('Allentown')
    expect(view.qa('#action-city optgroup').map((g) => g.label)).toEqual(['PA', 'NJ'])

    await fill(view.q('#action-address'), '40 Oak Ave ')
    await fill(view.q('#action-city'), 'Edison')
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions').map((c) => c.body)).toEqual([
      { action_type: 'confirmed_address', note: null, status: null, outcome: null, waiting_on: null, version: 3, address: '40 Oak Ave', city: 'Edison' },
    ])
    expect(view.banners()).toContain('ok: Logged: confirmed the address. The order now goes to 40 Oak Ave, Edison (route NJ-3).')
  })

  it('says so when the case does not exist', async () => {
    const view = await mountApp('/cases/999', caseServer(USERS.dana, damagedCase()))
    expect(view.banners()).toEqual(['error: Not found'])
  })
})

const MICHAEL = { id: 1, name: 'Michael Smith' }
const FULL = { total: 4, free: 0, on_run: 0, full: 4 }
const WAITING = dispatch('pending', {
  position: 1,
  drivers: FULL,
  summary: 'waiting for a free driver (1st in line)',
  message: 'Waiting for a free driver: all 4 drivers are full. It goes to the next driver who finishes a run (1st in line).',
})
const HELD = dispatch('under_review', {
  summary: 'held under review',
  message: 'Held under review after a failed delivery. Schedule a redelivery to send it back to dispatch.',
})

// A failed attempt whose order the driver couldn't deliver: held under review until the redelivery.
function failedCase(orderStatus = 'under-review', orderDispatch = HELD, driver = null) {
  const base = damagedCase()
  return damagedCase({
    type: 'failed_attempt',
    order_status: orderStatus,
    route: null,
    order: { ...base.order, status: orderStatus, delivered_at: null, driver },
    order_dispatch: orderDispatch,
    recommendation: {
      rule: 'failed_attempt.next',
      action: 'Schedule the redelivery',
      why: 'The first step for a failed attempt case is done.',
      customer_update: false,
      prefill: { action_type: 'scheduled_redelivery', note: 'Redelivery booked for the agreed window.', status: null, outcome: null, waiting_on: null },
      alternatives: [],
    },
  })
}

describe('Dispatch status', () => {
  it.each([
    ['under-review', HELD, null],
    ['pending', WAITING, null],
    [
      'pending',
      dispatch('pending', {
        position: 2,
        drivers: { total: 4, free: 1, on_run: 0, full: 3 },
        message: 'Waiting in dispatch (2nd in line). 1 of 4 drivers is free, so the next auto-assign gives it out; a manager can also assign it now.',
      }),
      null,
    ],
    ['assigned', dispatch('assigned', { driver: MICHAEL, message: 'Assigned to Michael Smith; not out yet.' }), MICHAEL],
    [
      'assigned',
      dispatch('assigned', {
        driver: MICHAEL,
        message: 'Assigned to Michael Smith; not out yet. TRK-ABC123 went back to pending to make room for this redelivery.',
      }),
      MICHAEL,
    ],
    ['out-for-delivery', dispatch('out_for_delivery', { driver: MICHAEL, message: 'Out for delivery with Michael Smith.' }), MICHAEL],
    ['completed', dispatch('completed', { message: 'Delivered.' }), null],
    ['pending', dispatch('contract_carrier', { carrier: 'Keystone Freight', message: "With the carrier (Keystone Freight); the fleet doesn't deliver it." }), null],
  ])('shows where a %s order stands: %o', async (orderStatus, orderDispatch, driver) => {
    const view = await mountApp('/cases/83', caseServer(USERS.dana, failedCase(orderStatus, orderDispatch, driver)))
    expect(view.text('.dispatch-note dt')).toBe('Dispatch')
    expect(view.text('.dispatch-note dd')).toBe(orderDispatch.message)
    expect(view.q('.dispatch-note').dataset.status).toBe(orderStatus)
  })

  it('says where the order went after scheduling the redelivery, then follows the driver picking it up', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] })
    const server = caseServer(USERS.dana, failedCase(), {
      onAction: (body, current) => {
        if (body.action_type !== 'scheduled_redelivery') return undefined
        server.state.case = {
          ...current,
          version: current.version + 1,
          order_status: 'pending',
          order: { ...current.order, status: 'pending' },
          order_dispatch: WAITING,
          recommendation: {
            rule: 'redelivery_under_way',
            action: 'Wait for the redelivery, then resolve the case',
            why: "A redelivery is scheduled and the order is back with dispatch. No action is needed until it's delivered; the driver's report will show here.",
            customer_update: false,
            prefill: null,
            alternatives: [],
          },
        }
        return reply(server.state.case)
      },
    })
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Fill in the form'))
    await submit(form(view))

    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body).toMatchObject({ action_type: 'scheduled_redelivery' })
    expect(view.banners()).toContain('ok: Logged: scheduled a redelivery. Sent back to dispatch: waiting for a free driver (1st in line).')
    expect(view.text('.dispatch-note dd')).toBe(WAITING.message)
    expect(view.text('.rec-action')).toBe('Wait for the redelivery, then resolve the case')
    expect(view.button('Fill in the form')).toBeNull() // nothing to submit: never "schedule it again"

    // A driver finishes their run and gets it; the next poll shows it.
    server.state.case = {
      ...server.state.case,
      order_status: 'assigned',
      order: { ...server.state.case.order, status: 'assigned', driver: MICHAEL },
      order_dispatch: dispatch('assigned', { driver: MICHAEL, summary: 'assigned to Michael Smith', message: 'Assigned to Michael Smith; not out yet.' }),
      generated_at: '2026-12-03T18:00:03Z',
    }
    await act(async () => vi.advanceTimersByTime(3000))
    await settle()
    expect(view.text('.dispatch-note dd')).toBe('Assigned to Michael Smith; not out yet.')
    expect(view.q('.dispatch-note').dataset.status).toBe('assigned')
  })

  it('names the driver and the order that made room when the redelivery took a slot at once', async () => {
    const server = caseServer(USERS.dana, failedCase(), {
      onAction: (body, current) => {
        server.state.case = {
          ...current,
          version: current.version + 1,
          order_status: 'assigned',
          order: { ...current.order, status: 'assigned', driver: { id: 3, name: 'Dale Torres' } },
          order_dispatch: dispatch('assigned', {
            driver: { id: 3, name: 'Dale Torres' },
            summary: 'assigned to Dale Torres; TRK-ABC123 went back to pending to make room',
            message: 'Assigned to Dale Torres; not out yet. TRK-ABC123 went back to pending to make room for this redelivery.',
          }),
        }
        return reply(server.state.case)
      },
    })
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-type'), 'scheduled_redelivery')
    await submit(form(view))
    expect(view.banners()).toContain(
      'ok: Logged: scheduled a redelivery. Sent back to dispatch: assigned to Dale Torres; TRK-ABC123 went back to pending to make room.',
    )
  })

  it('keeps the plain saved line when the order was not held (nothing went back to dispatch)', async () => {
    const view = await mountApp('/cases/83', caseServer(USERS.dana, failedCase('pending', WAITING)))
    await fill(view.q('#action-type'), 'scheduled_redelivery')
    await submit(form(view))
    expect(view.banners()).toContain('ok: Logged: scheduled a redelivery.')
  })
})

describe('Customer update', () => {
  const card = (view) => view.q('.update-card')
  const bodyField = (view) => view.q('#update-body')
  const sendForm = (view) => view.q('.update-form')

  it('drafts, edits and logs an update as sent, saying nothing actually goes out', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    expect(card(view).textContent).toContain('nothing is actually emailed or texted')
    expect(view.text('.update-sim')).toBe('Simulated')

    await view.click(view.button('Draft an update'))
    expect(server.sent('GET', '/api/exceptions/83/draft')).toHaveLength(1)
    expect(bodyField(view).value).toBe(
      'Hello Lehigh Valley Medical Supply team, your order TRK-3FF5TM (version 3). — Dana, RouteWise Distribution',
    )
    expect(document.activeElement).toBe(bodyField(view))
    expect(view.text('.update-meta')).toMatch(/Template: Damaged, in progress · from version 3$/)

    await fill(bodyField(view), 'Hello Lehigh Valley Medical Supply team, a replacement is on its way.  ')
    expect(view.text('label[for="update-body"]')).toBe('Message to Lehigh Valley Medical Supply (edited)')
    await submit(sendForm(view))

    expect(server.sent('POST', '/api/exceptions/83/messages').map((c) => c.body)).toEqual([
      { body: 'Hello Lehigh Valley Medical Supply team, a replacement is on its way.', version: 3 },
    ])
    expect(view.banners()).toEqual(['ok: Update logged as sent. It is on the timeline. Nothing was emailed or texted: sending is simulated.'])
    expect(view.text('.queue-updated')).toMatch(/^Version 4/)
    expect(bodyField(view)).toBeNull()
    expect(view.button('Draft an update')).not.toBeNull()

    // the timeline shows the update as a message, marked as simulated
    const last = view.qa('.tl-entry').at(-1)
    expect(last.dataset.source).toBe('message')
    expect(last.querySelector('.tl-head').textContent).toBe('Customer update sent · simulated, not actually delivered')
    expect(last.querySelector('.tl-message').textContent).toBe('Hello Lehigh Valley Medical Supply team, a replacement is on its way.')
    expect(last.querySelector('.tl-meta').textContent).toMatch(/Dana Whitfield · Dispatcher · Customer update$/)
  })

  it('refuses an empty update without sending it', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Draft an update'))
    await fill(bodyField(view), '   ')
    await submit(sendForm(view))
    expect(view.text('#update-body-error')).toBe('Write the update, or get a new draft.')
    expect(bodyField(view).getAttribute('aria-invalid')).toBe('true')
    expect(server.sent('POST', '/api/exceptions/83/messages')).toHaveLength(0)
  })

  it('on a 409 keeps the text, and sends it against the latest version after Keep my text', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Draft an update'))
    await fill(bodyField(view), 'My careful wording.')

    server.state.case = { ...server.state.case, version: 4, generated_at: '2026-12-03T18:00:20Z' }
    await submit(sendForm(view))
    expect(view.banners()).toEqual([
      'warn: Not sent. Marcus Lee updated this case 12s ago. Reload to see it. Your text is kept. Get a new draft so the update matches the case, or keep your text and check it.Get a new draftKeep my text',
    ])
    expect(bodyField(view).value).toBe('My careful wording.')

    await view.click(view.button('Keep my text'))
    expect(view.banners()).toEqual([
      'info: Your text is kept and will be sent against version 4. Check it still matches the case, then mark it as sent.',
    ])
    expect(view.text('.update-meta')).toMatch(/from version 4$/)
    await submit(sendForm(view))
    expect(server.sent('POST', '/api/exceptions/83/messages').map((c) => c.body)).toEqual([
      { body: 'My careful wording.', version: 3 },
      { body: 'My careful wording.', version: 4 },
    ])
    expect(view.banners()[0]).toMatch(/^ok: Update logged as sent/)
  })

  it('on a 409 can start again from a new draft', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Draft an update'))
    server.state.case = { ...server.state.case, version: 4, status: 'waiting', waiting_on: 'customer' }
    await submit(sendForm(view))
    await view.click(view.button('Get a new draft'))
    expect(bodyField(view).value).toMatch(/\(version 4\)/)
    expect(view.text('.update-meta')).toMatch(/Template: Damaged, waiting · from version 4$/)
    expect(view.banners()).toEqual(['info: New draft from version 4.'])
  })

  it('says when the case changes under an open draft', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] })
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Draft an update'))
    server.state.case = {
      ...server.state.case,
      version: 4,
      generated_at: '2026-12-03T18:00:03Z',
      timeline: [...server.state.case.timeline, entry('action:9', '2026-12-03T18:00:02Z', 'action', 'Resolved', { actor: actor('staff', 'Marcus Lee', 'dispatcher') })],
    }
    await act(async () => vi.advanceTimersByTime(3000))
    await settle()
    expect(view.banners()).toEqual([
      'info: Marcus Lee changed this case after the draft was made (version 3 → 4), so the draft may no longer match it.Get a new draftKeep my text',
    ])
  })

  it('moves unsaved action-form input along when the update is sent from the same version', async () => {
    const server = caseServer(USERS.dana, damagedCase())
    const view = await mountApp('/cases/83', server)
    await fill(view.q('#action-note'), 'Half-written note')
    await view.click(view.button('Draft an update'))
    await submit(sendForm(view))
    expect(view.banners()).not.toContainEqual(expect.stringMatching(/while you were typing/))
    await fill(view.q('#action-type'), 'note')
    await submit(form(view))
    expect(server.sent('POST', '/api/exceptions/83/actions')[0].body).toMatchObject({ note: 'Half-written note', version: 4 })
  })

  it("starts a draft from the recommendation's customer-update step", async () => {
    const rec = { ...damagedCase().recommendation, customer_update: true }
    const server = caseServer(USERS.dana, damagedCase({ recommendation: rec }))
    const view = await mountApp('/cases/83', server)
    expect(view.text('.rec-update p')).toBe('This step includes an update to the customer.')
    await view.click(view.button('Draft the update'))
    expect(server.sent('GET', '/api/exceptions/83/draft')).toHaveLength(1)
    expect(document.activeElement).toBe(bodyField(view))
  })

  it('is open to customer service too', async () => {
    const server = caseServer(USERS.lena, damagedCase({ permissions: PERMISSIONS.customer_service }))
    const view = await mountApp('/cases/83', server)
    await view.click(view.button('Draft an update'))
    await submit(sendForm(view))
    expect(server.sent('POST', '/api/exceptions/83/messages')).toHaveLength(1)
  })

  it('is hidden without permission', async () => {
    const perms = { ...PERMISSIONS.dispatcher, can_send_update: false }
    const view = await mountApp('/cases/83', caseServer(USERS.dana, damagedCase({ permissions: perms })))
    expect(card(view)).toBeNull()
  })
})
