// The New ticket page (POST /api/tickets): its checks, its request body, and how the sentiment
// result reads. Pure functions, so they are easy to test.

import { TICKET_CATEGORIES } from './labels.js'

export const TICKET_TEXT_MAX = 2000
export const EMPTY_TICKET = { tracking_number: '', category: '', customer_text: '' }

export function normalizeTracking(value) {
  return value.trim().toUpperCase()
}

export function validateTicket(form) {
  const errors = {}
  if (!normalizeTracking(form.tracking_number)) errors.tracking_number = 'Enter the tracking number.'
  else if (normalizeTracking(form.tracking_number).length > 40) errors.tracking_number = 'That is too long for a tracking number.'
  if (!TICKET_CATEGORIES.includes(form.category)) errors.category = 'Pick what the problem is.'
  const text = form.customer_text.trim()
  if (!text) errors.customer_text = "Paste or type the customer's words."
  else if (text.length > TICKET_TEXT_MAX) errors.customer_text = `Keep it under ${TICKET_TEXT_MAX} characters.`
  return errors
}

export function ticketBody(form) {
  return {
    tracking_number: normalizeTracking(form.tracking_number),
    category: form.category,
    customer_text: form.customer_text.trim(),
  }
}

// The open case a tracking number already has (from the queue's All open rows), if any:
// the ticket will join it instead of opening a new one.
export function openCaseFor(rows, tracking) {
  const wanted = normalizeTracking(tracking)
  if (!wanted || !rows) return null
  return rows.find((row) => row.tracking_number.toUpperCase() === wanted) ?? null
}

// One ticket's sentiment (TicketSentimentOut) in words, with `analyzed` for styling.
export function sentimentSummary(sentiment, enabled) {
  if (sentiment?.status === 'analyzed') {
    const share = sentiment.scores?.[sentiment.label] ?? sentiment.negativity ?? 0
    const label = sentiment.label ? sentiment.label[0].toUpperCase() + sentiment.label.slice(1) : 'Analyzed'
    return { analyzed: true, text: `${label} ${Math.round(share * 100)}%: ${sentiment.points} of 10 points for the customer's tone` }
  }
  if (sentiment?.status === 'failed') {
    return { analyzed: false, text: "Not analyzed: the sentiment service didn't answer. Open the case to analyze it again." }
  }
  return { analyzed: false, text: enabled === false ? 'Not analyzed: sentiment analysis is turned off.' : 'Not analyzed yet.' }
}
