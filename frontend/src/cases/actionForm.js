// The case page's action form (POST /api/exceptions/{id}/actions): its state, what it offers each
// role, and the same checks the backend makes (schemas.CaseActionIn, workspace.act), so a person
// hears about a missing outcome before anything is sent. Pure functions, so they are easy to test.

import { ACTION_LABELS, OUTCOME_LABELS, WAITING_ON_LABELS } from './labels.js'

export const NOTE_MAX = 1000

export const EMPTY_FORM = { action_type: '', note: '', status: '', outcome: '', waiting_on: '' }

// The form fields' element ids, and the order a person meets them (focus goes to the first with an error).
export const FIELD_IDS = {
  action_type: 'action-type',
  status: 'action-status-none',
  outcome: 'action-outcome',
  waiting_on: 'action-waiting-customer',
  note: 'action-note',
}
export const FIELD_ORDER = ['action_type', 'status', 'outcome', 'waiting_on', 'note']

// Customer service (and anyone on a resolved case, apart from a manager reopening it) may only add a note.
export function isNoteOnly(permissions) {
  return permissions.statuses.length === 0 && permissions.action_types.length === 1 && permissions.action_types[0] === 'note'
}

// A blank form. With only one action type allowed, it is already picked.
export function initialForm(permissions) {
  const only = permissions.action_types.length === 1 ? permissions.action_types[0] : ''
  return { ...EMPTY_FORM, action_type: only }
}

// The form as it will be sent: a blank action type becomes the only one allowed, if there is just one.
export function withDefaults(form, permissions) {
  if (form.action_type) return form
  return { ...form, action_type: initialForm(permissions).action_type }
}

// After a reload the case may allow less (someone else moved it on): keep what is typed, drop the
// choices that no longer apply, and say which. Returns { form, dropped: [words] }.
export function fitToPermissions(form, permissions) {
  const next = { ...form }
  const dropped = []
  if (next.action_type && !permissions.action_types.includes(next.action_type)) {
    dropped.push(`"${actionLabel(next.action_type)}"`)
    next.action_type = initialForm(permissions).action_type
  }
  if (next.status && !permissions.statuses.includes(next.status)) {
    dropped.push('the status change')
    next.status = ''
    next.outcome = ''
    next.waiting_on = ''
  } else if (next.status === 'resolved' && next.outcome && !permissions.outcomes.includes(next.outcome)) {
    dropped.push('the outcome')
    next.outcome = ''
  }
  return { form: next, dropped }
}

// Changing the status clears the fields that belong to another status, so a resolved-then-changed
// form never sends a stray outcome (the backend refuses one without "resolved").
export function setField(form, name, value) {
  const next = { ...form, [name]: value }
  if (name === 'status') {
    if (value !== 'resolved') next.outcome = ''
    if (value !== 'waiting') next.waiting_on = ''
  }
  return next
}

// The form filled in from a recommendation's prefill (or an alternative's). Only what this viewer may
// submit now is kept; nothing is sent until they press the button.
export function prefillForm(prefill, permissions) {
  const blank = initialForm(permissions)
  if (!prefill) return blank
  const status = prefill.status && permissions.statuses.includes(prefill.status) ? prefill.status : ''
  return {
    action_type: permissions.action_types.includes(prefill.action_type) ? prefill.action_type : blank.action_type,
    note: prefill.note ?? '',
    status,
    outcome: status === 'resolved' && permissions.outcomes.includes(prefill.outcome) ? prefill.outcome : '',
    waiting_on: status === 'waiting' && prefill.waiting_on ? prefill.waiting_on : '',
  }
}

// What a prefill asked for that this viewer can't submit now (e.g. customer service can't change status).
// `current` is the case's status now: a prefill asking for it is already done, not a gap.
export function prefillGaps(prefill, permissions, current = null) {
  if (!prefill) return []
  const gaps = []
  if (!permissions.action_types.includes(prefill.action_type)) gaps.push(`log "${actionLabel(prefill.action_type)}"`)
  if (prefill.status && prefill.status !== current && !permissions.statuses.includes(prefill.status)) gaps.push('change the status')
  else if (prefill.status === 'resolved' && prefill.outcome && !permissions.outcomes.includes(prefill.outcome)) {
    gaps.push(`resolve it as ${OUTCOME_LABELS[prefill.outcome]?.toLowerCase() ?? prefill.outcome}`)
  }
  return gaps
}

export function isDirty(form, baseline) {
  return Object.keys(EMPTY_FORM).some((key) => (form[key] ?? '') !== (baseline[key] ?? ''))
}

// Field name -> message. Empty when the form can be sent.
export function validateForm(form, permissions) {
  const errors = {}
  const note = form.note.trim()
  if (!form.action_type) errors.action_type = 'Pick what you did.'
  else if (!permissions.action_types.includes(form.action_type)) errors.action_type = "You can't log that on this case."

  if (form.status) {
    if (!permissions.statuses.includes(form.status)) errors.status = "That status change isn't possible now."
    else if (form.status === 'resolved') {
      if (!form.outcome) errors.outcome = 'Pick how the case was resolved.'
      else if (!permissions.outcomes.includes(form.outcome)) {
        errors.outcome = "That outcome isn't possible while the order is held. Schedule the redelivery first."
      }
    } else if (form.status === 'waiting' && !form.waiting_on) {
      errors.waiting_on = 'Pick who the case is waiting on.'
    }
  }

  if (form.action_type === 'note' && !form.status && !note) errors.note = 'Write the note.'
  if (note.length > NOTE_MAX) errors.note = `Keep the note under ${NOTE_MAX} characters.`
  return errors
}

// The request body. Blank fields become null; outcome and waiting_on only travel with their status.
export function actionBody(form, version) {
  const status = form.status || null
  return {
    action_type: form.action_type,
    note: form.note.trim() || null,
    status,
    outcome: status === 'resolved' ? form.outcome || null : null,
    waiting_on: status === 'waiting' ? form.waiting_on || null : null,
    version,
  }
}

export function actionLabel(actionType) {
  return ACTION_LABELS[actionType] ?? actionType
}

// The words for a status change, from where the case is now.
export function statusOptionLabel(status, current) {
  if (status === 'resolved') return 'Resolve'
  if (status === 'waiting') return 'Set waiting'
  if (current === 'resolved') return 'Reopen'
  if (current === 'open') return 'Start work (in progress)'
  return 'Back in progress'
}

export function waitingOnLabel(waitingOn) {
  return `On the ${WAITING_ON_LABELS[waitingOn] ?? waitingOn}`
}

export function submitLabel(form, current) {
  if (form.status === 'resolved') return form.action_type === 'note' ? 'Resolve case' : 'Log and resolve'
  if (form.status === 'in_progress' && current === 'resolved') return 'Reopen case'
  if (form.status) return form.action_type === 'note' ? 'Change status' : 'Log and change status'
  return form.action_type === 'note' ? 'Add note' : 'Log action'
}

// The 'Saved' line after a submit. `dispatch` (the reply's order_dispatch) when the submit sent a
// held order back to dispatch for a redelivery: the line then says where the order went.
export function savedMessage(body, dispatch = null) {
  const logged = `Logged: ${actionLabel(body.action_type).toLowerCase()}.`
  if (dispatch) {
    const saved = body.status === 'resolved' ? savedMessage(body) : logged
    return `${saved} Sent back to dispatch: ${dispatch.summary}.`
  }
  if (body.status === 'resolved') return `Case resolved: ${(OUTCOME_LABELS[body.outcome] ?? body.outcome).toLowerCase()}.`
  if (body.status === 'waiting') return `Saved. The case is waiting on the ${body.waiting_on}.`
  if (body.status === 'in_progress') return 'Saved. The case is in progress.'
  return body.action_type === 'note' ? 'Note added.' : logged
}
