// The case timeline (CaseOut.timeline) in words: who did each thing, and what changed.

import { CASE_STATUS_LABELS, ORIGIN_LABELS, STAFF_ROLE_LABELS, TIMELINE_SOURCE_LABELS } from './labels.js'

const KIND_LABELS = { driver: 'Driver', carrier: 'Carrier', system: 'Automatic', import: 'CSV import' }

// "Dana Whitfield · Dispatcher", "Keystone Freight · Carrier", "RouteWise · Automatic".
// An unnamed driver (the API names them "Driver") is just "Driver", not "Driver · Driver".
export function actorText(actor) {
  if (!actor) return ''
  const kind = actor.kind === 'staff' ? (STAFF_ROLE_LABELS[actor.role] ?? actor.role ?? null) : KIND_LABELS[actor.kind]
  if (!kind || kind === actor.name) return actor.name
  return `${actor.name} · ${kind}`
}

// Where the entry came from: for a shipment event the system that reported it ("Carrier portal"),
// otherwise the source ("Customer ticket", "Case history"). Null when the actor already says it
// (an order placed by the "Store website").
export function sourceText(entry) {
  const source = entry.origin ? (ORIGIN_LABELS[entry.origin] ?? entry.origin) : (TIMELINE_SOURCE_LABELS[entry.source] ?? entry.source)
  return source === entry.actor?.name ? null : source
}

// "Open → In progress", or null when the entry changed no status.
export function statusChangeText(entry) {
  if (!entry.to_status) return null
  const to = CASE_STATUS_LABELS[entry.to_status] ?? entry.to_status
  if (!entry.from_status) return to
  return `${CASE_STATUS_LABELS[entry.from_status] ?? entry.from_status} → ${to}`
}

// Who made the newest change in the case history (every version bump writes a history line).
export function lastChangeBy(timeline) {
  for (let i = (timeline?.length ?? 0) - 1; i >= 0; i -= 1) {
    const entry = timeline[i]
    if (entry.source === 'action' || entry.source === 'ticket' || entry.source === 'message') return entry.actor?.name ?? null
  }
  return null
}
