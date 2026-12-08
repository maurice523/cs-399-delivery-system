import { describe, expect, it } from 'vitest'
import {
  EMPTY_FORM,
  actionBody,
  citiesByState,
  findCity,
  fitToPermissions,
  initialForm,
  isDirty,
  isNoteOnly,
  prefillForm,
  prefillGaps,
  savedMessage,
  setField,
  startAddressFix,
  statusOptionLabel,
  submitLabel,
  validateForm,
  withDefaults,
} from './actionForm.js'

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

// What GET /api/exceptions/{id} gives each viewer (CasePermissionsOut).
const dispatcher = { statuses: ['waiting', 'resolved'], action_types: ALL_ACTIONS, outcomes: ALL_OUTCOMES }
const held = { ...dispatcher, outcomes: ['returned_to_sender', 'credited', 'reshipped', 'no_action_needed'] }
const customerService = { statuses: [], action_types: ['note'], outcomes: [] }
const managerOnResolved = { statuses: ['in_progress'], action_types: ['note'], outcomes: [] }

const form = (fields) => ({ ...EMPTY_FORM, ...fields })

describe('who gets what', () => {
  it('gives customer service a note box only', () => {
    expect(isNoteOnly(customerService)).toBe(true)
    expect(isNoteOnly(dispatcher)).toBe(false)
    expect(isNoteOnly(managerOnResolved)).toBe(false) // a manager may reopen
  })

  it('picks the action type already when only one is allowed', () => {
    expect(initialForm(customerService).action_type).toBe('note')
    expect(initialForm(dispatcher).action_type).toBe('')
    expect(withDefaults(form({ note: 'hi' }), customerService).action_type).toBe('note')
    expect(withDefaults(form({ action_type: 'called_customer' }), dispatcher).action_type).toBe('called_customer')
  })
})

describe('setField', () => {
  it('clears the outcome and waiting-on when the status moves away from them', () => {
    const resolved = form({ status: 'resolved', outcome: 'reshipped' })
    expect(setField(resolved, 'status', 'waiting')).toMatchObject({ status: 'waiting', outcome: '' })
    const waiting = form({ status: 'waiting', waiting_on: 'carrier' })
    expect(setField(waiting, 'status', '')).toMatchObject({ status: '', waiting_on: '' })
    expect(setField(waiting, 'note', 'x')).toMatchObject({ waiting_on: 'carrier', note: 'x' })
  })
})

describe('prefillForm', () => {
  const reship = { action_type: 'requested_reship', note: 'Replacement requested.', status: 'resolved', outcome: 'reshipped', waiting_on: null }

  it('fills in everything the viewer may submit', () => {
    expect(prefillForm(reship, dispatcher)).toEqual(
      form({
        action_type: 'requested_reship',
        note: 'Replacement requested.',
        status: 'resolved',
        outcome: 'reshipped',
        waiting_on: '',
      }),
    )
  })

  it('keeps waiting-on only with the waiting status', () => {
    const wait = { action_type: 'called_customer', note: null, status: 'waiting', outcome: null, waiting_on: 'customer' }
    expect(prefillForm(wait, dispatcher)).toMatchObject({ status: 'waiting', waiting_on: 'customer', note: '' })
  })

  it('leaves out an outcome a held order can not take', () => {
    const redeliver = { ...reship, action_type: 'scheduled_redelivery', outcome: 'redelivered' }
    expect(prefillForm(redeliver, held)).toMatchObject({ status: 'resolved', outcome: '' })
    expect(prefillGaps(redeliver, held)).toEqual(['resolve it as redelivered'])
  })

  it('drops what customer service can not do, and says so', () => {
    expect(prefillForm(reship, customerService)).toMatchObject({ action_type: 'note', status: '', outcome: '' })
    expect(prefillGaps(reship, customerService)).toEqual(['log "Requested a reship"', 'change the status'])
  })

  it('does not count a status the case already has as a gap', () => {
    const keep = { action_type: 'note', note: 'x', status: 'in_progress', outcome: null, waiting_on: null }
    expect(prefillGaps(keep, customerService, 'in_progress')).toEqual([])
  })

  it('gives a blank form without a prefill', () => {
    expect(prefillForm(null, customerService)).toEqual(form({ action_type: 'note' }))
    expect(prefillGaps(null, dispatcher)).toEqual([])
  })
})

describe('fitToPermissions', () => {
  it('keeps typed input that still applies after a reload', () => {
    const typed = form({ action_type: 'called_customer', note: 'Left a voicemail', status: 'waiting', waiting_on: 'customer' })
    expect(fitToPermissions(typed, dispatcher)).toEqual({ form: typed, dropped: [] })
  })

  it('drops choices the case no longer allows, keeping the note', () => {
    const typed = form({ action_type: 'called_customer', note: 'Left a voicemail', status: 'resolved', outcome: 'reshipped' })
    const { form: fitted, dropped } = fitToPermissions(typed, managerOnResolved)
    expect(fitted).toEqual(form({ action_type: 'note', note: 'Left a voicemail' }))
    expect(dropped).toEqual(['"Called the customer"', 'the status change'])
  })

  it('drops only the outcome when the order became held', () => {
    const typed = form({ action_type: 'note', status: 'resolved', outcome: 'redelivered' })
    expect(fitToPermissions(typed, held)).toEqual({ form: form({ action_type: 'note', status: 'resolved' }), dropped: ['the outcome'] })
  })
})

describe('validateForm', () => {
  it('asks what was done', () => {
    expect(validateForm(form({ note: 'x' }), dispatcher)).toEqual({ action_type: 'Pick what you did.' })
  })

  it('refuses an action the viewer may not log', () => {
    expect(validateForm(form({ action_type: 'issued_credit' }), customerService).action_type).toBe("You can't log that on this case.")
  })

  it('needs words for a bare note', () => {
    expect(validateForm(form({ action_type: 'note', note: '   ' }), customerService)).toEqual({ note: 'Write the note.' })
    expect(validateForm(form({ action_type: 'note', note: 'Customer called' }), customerService)).toEqual({})
    // a status change is enough on its own
    expect(validateForm(form({ action_type: 'note', status: 'in_progress' }), managerOnResolved)).toEqual({})
  })

  it('needs an outcome to resolve, and one the order can take', () => {
    expect(validateForm(form({ action_type: 'note', status: 'resolved' }), dispatcher)).toEqual({ outcome: 'Pick how the case was resolved.' })
    expect(validateForm(form({ action_type: 'note', status: 'resolved', outcome: 'redelivered' }), held).outcome).toMatch(/held/)
    expect(validateForm(form({ action_type: 'requested_reship', status: 'resolved', outcome: 'reshipped' }), held)).toEqual({})
  })

  it('needs to know who a waiting case waits on', () => {
    expect(validateForm(form({ action_type: 'called_customer', status: 'waiting' }), dispatcher)).toEqual({
      waiting_on: 'Pick who the case is waiting on.',
    })
  })

  it('refuses a status the case can not move to', () => {
    expect(validateForm(form({ action_type: 'note', note: 'x', status: 'resolved', outcome: 'credited' }), customerService).status).toBeTruthy()
  })

  it('caps the note at 1000 characters', () => {
    expect(validateForm(form({ action_type: 'note', note: 'x'.repeat(1001) }), customerService).note).toMatch(/1000/)
  })
})

describe('actionBody', () => {
  it('sends blanks as null and the version the person started from', () => {
    expect(actionBody(form({ action_type: 'note', note: '  Hello  ' }), 4)).toEqual({
      action_type: 'note',
      note: 'Hello',
      status: null,
      outcome: null,
      waiting_on: null,
      version: 4,
    })
  })

  it('sends the outcome only with resolved, and waiting-on only with waiting', () => {
    expect(actionBody(form({ action_type: 'note', status: 'resolved', outcome: 'credited', waiting_on: 'customer' }), 2)).toMatchObject({
      status: 'resolved',
      outcome: 'credited',
      waiting_on: null,
    })
    expect(actionBody(form({ action_type: 'note', status: 'waiting', outcome: 'credited', waiting_on: 'carrier' }), 2)).toMatchObject({
      status: 'waiting',
      outcome: null,
      waiting_on: 'carrier',
    })
  })
})

describe('words', () => {
  it('names the status choices from where the case is', () => {
    expect(statusOptionLabel('resolved', 'open')).toBe('Resolve')
    expect(statusOptionLabel('waiting', 'open')).toBe('Set waiting')
    expect(statusOptionLabel('in_progress', 'open')).toBe('Start work (in progress)')
    expect(statusOptionLabel('in_progress', 'waiting')).toBe('Back in progress')
    expect(statusOptionLabel('in_progress', 'resolved')).toBe('Reopen')
  })

  it('labels the submit button by what it will do', () => {
    expect(submitLabel(form({ action_type: 'note' }), 'open')).toBe('Add note')
    expect(submitLabel(form({ action_type: 'called_customer' }), 'open')).toBe('Log action')
    expect(submitLabel(form({ action_type: 'note', status: 'resolved' }), 'open')).toBe('Resolve case')
    expect(submitLabel(form({ action_type: 'requested_reship', status: 'resolved' }), 'open')).toBe('Log and resolve')
    expect(submitLabel(form({ action_type: 'note', status: 'in_progress' }), 'resolved')).toBe('Reopen case')
    expect(submitLabel(form({ action_type: 'called_customer', status: 'waiting' }), 'open')).toBe('Log and change status')
  })

  it('confirms what was saved', () => {
    expect(savedMessage({ action_type: 'note', status: 'resolved', outcome: 'returned_to_sender' })).toBe('Case resolved: returned to sender.')
    expect(savedMessage({ action_type: 'note', status: 'waiting', waiting_on: 'carrier' })).toBe('Saved. The case is waiting on the carrier.')
    expect(savedMessage({ action_type: 'note', status: 'in_progress' })).toBe('Saved. The case is in progress.')
    expect(savedMessage({ action_type: 'note', status: null })).toBe('Note added.')
    expect(savedMessage({ action_type: 'called_customer', status: null })).toBe('Logged: called the customer.')
  })

  it('says where the order went after a redelivery sent it back to dispatch', () => {
    const redelivery = { action_type: 'scheduled_redelivery', status: 'in_progress' }
    expect(savedMessage(redelivery, { summary: 'assigned to Michael Smith' })).toBe(
      'Logged: scheduled a redelivery. Sent back to dispatch: assigned to Michael Smith.',
    )
    expect(savedMessage({ ...redelivery, status: null }, { summary: 'waiting for a free driver (1st in line)' })).toBe(
      'Logged: scheduled a redelivery. Sent back to dispatch: waiting for a free driver (1st in line).',
    )
    expect(savedMessage({ ...redelivery, status: 'resolved', outcome: 'redelivered' }, { summary: 'assigned to Dale Torres' })).toBe(
      'Case resolved: redelivered. Sent back to dispatch: assigned to Dale Torres.',
    )
  })

  it('tells a changed form from a blank one', () => {
    const blank = initialForm(customerService)
    expect(isDirty(blank, blank)).toBe(false)
    expect(isDirty({ ...blank, note: 'x' }, blank)).toBe(true)
  })
})

describe('address correction', () => {
  const canFix = { ...dispatcher, can_correct_address: true }
  const cannotFix = { ...dispatcher, can_correct_address: false }
  const cities = [
    { city: 'Edison', state: 'NJ', route_code: 'NJ-3', carrier_name: 'RouteWise Fleet', carrier_kind: 'company' },
    { city: 'Newark', state: 'NJ', route_code: 'NJ-7', carrier_name: 'RouteWise Fleet', carrier_kind: 'company' },
    { city: 'Allentown', state: 'PA', route_code: 'PA-3', carrier_name: 'Keystone Freight', carrier_kind: 'contract' },
  ]
  const fixing = form({ action_type: 'confirmed_address', fix_address: true, address: '40 Oak Ave', city: 'Edison' })

  it("starts from the order's current address", () => {
    const started = startAddressFix(form({ action_type: 'confirmed_address' }), { address: '1 Main St', city: 'Newark' })
    expect(started).toMatchObject({ fix_address: true, address: '1 Main St', city: 'Newark' })
  })

  it('sends address and city only with "Confirmed the address"', () => {
    expect(actionBody(fixing, 3)).toMatchObject({ action_type: 'confirmed_address', address: '40 Oak Ave', city: 'Edison' })
    expect(actionBody(form({ ...fixing, fix_address: false }), 3)).not.toHaveProperty('address')
    expect(actionBody(form({ ...fixing, action_type: 'called_customer' }), 3)).not.toHaveProperty('city')
  })

  it('clears the correction when the action changes or the box is unticked', () => {
    expect(setField(fixing, 'action_type', 'called_customer')).toMatchObject({ fix_address: false, address: '', city: '' })
    expect(setField(fixing, 'fix_address', false)).toMatchObject({ fix_address: false, address: '', city: '' })
    expect(setField(fixing, 'note', 'x')).toMatchObject({ fix_address: true, city: 'Edison' })
  })

  it('checks the street and the city against the served list', () => {
    expect(validateForm(fixing, canFix, cities)).toEqual({})
    expect(validateForm({ ...fixing, city: 'edison' }, canFix, cities)).toEqual({})
    expect(validateForm({ ...fixing, address: 'x' }, canFix, cities).address).toMatch(/street address/)
    expect(validateForm({ ...fixing, city: '' }, canFix, cities).city).toBe('Pick the city.')
    expect(validateForm({ ...fixing, city: 'Springfield' }, canFix, cities).city).toMatch(/We don't deliver to Springfield/)
    expect(validateForm({ ...fixing, city: 'Springfield' }, canFix, null)).toEqual({}) // the backend checks it then
    expect(validateForm(fixing, cannotFix, cities).address).toMatch(/pending or held under review/)
  })

  it('drops the correction after a reload that no longer allows it', () => {
    const { form: fitted, dropped } = fitToPermissions(fixing, cannotFix)
    expect(fitted).toMatchObject({ action_type: 'confirmed_address', fix_address: false, address: '' })
    expect(dropped).toEqual(['the address correction'])
  })

  it('is not dirty until something is typed', () => {
    expect(isDirty(prefillForm(null, dispatcher), initialForm(dispatcher))).toBe(false)
    expect(isDirty(fixing, initialForm(dispatcher))).toBe(true)
  })

  it('groups the cities by state', () => {
    expect(citiesByState(cities).map(([state, list]) => [state, list.map((c) => c.city)])).toEqual([
      ['NJ', ['Edison', 'Newark']],
      ['PA', ['Allentown']],
    ])
    expect(findCity(cities, ' NEWARK ').route_code).toBe('NJ-7')
  })

  it('says where the order now goes', () => {
    const body = actionBody(fixing, 3)
    expect(savedMessage(body, null, { address: '40 Oak Ave', city: 'Edison', route: 'NJ-3' })).toBe(
      'Logged: confirmed the address. The order now goes to 40 Oak Ave, Edison (route NJ-3).',
    )
  })
})
