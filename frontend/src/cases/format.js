// Turning queue rows (GET /api/exceptions) into the words and numbers the queue shows.
// Pure functions, so they are easy to test.

import { CASE_STATUS_LABELS, OUTCOME_LABELS, SEGMENT_LABELS, TYPE_LABELS, WAITING_ON_LABELS } from './labels.js'

// '3:42:10 PM': when a polled page last heard from the server.
export function updatedAt(iso) {
  return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })
}

// 'Dec 2, 3:42 PM', always with the date (a timeline spans days).
export function formatStamp(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  return `${date.toLocaleDateString([], { month: 'short', day: 'numeric' })}, ${date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
}

export const VIEWS = [
  { key: 'mine', label: 'Mine', empty: 'You own no open cases. Take one from Unassigned.' },
  { key: 'unassigned', label: 'Unassigned', empty: 'Every open case has an owner.' },
  { key: 'all_open', label: 'All open', empty: 'No open cases. New problems show up here on their own.' },
  { key: 'waiting', label: 'Waiting', empty: 'No cases are waiting on a customer or carrier.' },
  { key: 'resolved_today', label: 'Resolved today', empty: 'No cases resolved since midnight.' },
]
export const DEFAULT_VIEW = 'all_open'

// Customer service can't own cases, so "Mine" would always be empty for them.
export function viewsFor(role) {
  return role === 'customer_service' ? VIEWS.filter((v) => v.key !== 'mine') : VIEWS
}

export function parseView(value, role) {
  return viewsFor(role).some((v) => v.key === value) ? value : DEFAULT_VIEW
}

// '52m', '1h 40m', '2d 3h': the same short form the backend uses in factor labels.
export function formatDuration(minutes) {
  const total = Math.floor(Math.abs(minutes))
  const days = Math.floor(total / 1440)
  const hours = Math.floor((total % 1440) / 60)
  const mins = total % 60
  if (days) return hours ? `${days}d ${hours}h` : `${days}d`
  if (hours) return mins ? `${hours}h ${mins}m` : `${hours}h`
  return `${mins}m`
}

// A factor chip reads "label +points", e.g. "Overdue +30".
export function chipText(factor) {
  return `${factor.label} +${factor.points}`
}

export function isSentiment(factor) {
  return factor.key === 'driver_sentiment' || factor.key === 'cs_sentiment'
}

// Sentiment chips open the quoted words and the model's scores.
export function hasQuote(factor) {
  return isSentiment(factor) && Boolean(factor.text)
}

export function sentimentSource(factor) {
  return factor.key === 'driver_sentiment' ? "Driver's message" : "Customer's words"
}

// Every label the model scored, highest first, as whole percentages.
export function sentimentScores(factor) {
  if (!factor.scores) return []
  return Object.entries(factor.scores)
    .map(([label, score]) => ({ label, score, percent: Math.round(score * 100) }))
    .sort((a, b) => b.score - a.score)
}

// The deadline relative to `nowMs` (use the server's generated_at so it agrees with the score).
// Resolved cases don't count down, so they get no relative text.
export function deadlineInfo(row, nowMs) {
  if (!row.promised_by) return { relative: 'No deadline', overdue: false }
  if (row.status === 'resolved') return { relative: null, overdue: false }
  const minutes = (Date.parse(row.promised_by) - nowMs) / 60000
  if (minutes <= 0) {
    return { relative: minutes > -1 ? 'Due now' : `Overdue ${formatDuration(minutes)}`, overdue: true }
  }
  return { relative: `Due in ${formatDuration(minutes)}`, overdue: false }
}

export function typeLabel(type) {
  return TYPE_LABELS[type] ?? type
}

export function segmentLabel(segment) {
  return segment ? (SEGMENT_LABELS[segment] ?? segment) : 'No segment'
}

export function caseStatusText(row) {
  if (row.status === 'waiting' && row.waiting_on) return `Waiting on ${WAITING_ON_LABELS[row.waiting_on] ?? row.waiting_on}`
  if (row.status === 'resolved' && row.outcome) return `Resolved: ${(OUTCOME_LABELS[row.outcome] ?? row.outcome).toLowerCase()}`
  return CASE_STATUS_LABELS[row.status] ?? row.status
}

// The age column's heading. A resolved row's age is how long the case was open, so any table with
// one says "Open for" (an open case's age is how long it has been open, so that fits it too).
export function ageHeaderFor(rows) {
  return rows?.some((row) => row.status === 'resolved') ? 'Open for' : 'Age'
}

export function ownerText(row) {
  return row.owner?.name ?? 'Unassigned'
}

// Colour only; the number itself is always shown.
export function scoreBand(score) {
  if (score >= 70) return 'high'
  if (score >= 40) return 'medium'
  return 'low'
}
