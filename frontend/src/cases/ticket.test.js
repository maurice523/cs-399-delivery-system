import { describe, expect, it } from 'vitest'
import { EMPTY_TICKET, normalizeTracking, openCaseFor, sentimentSummary, ticketBody, validateTicket } from './ticket.js'

const filled = { tracking_number: ' trk-uv2bvw ', category: 'damaged', customer_text: '  The glass is broken.  ' }

describe('validateTicket', () => {
  it('asks for every field on an empty form', () => {
    expect(validateTicket(EMPTY_TICKET)).toEqual({
      tracking_number: 'Enter the tracking number.',
      category: 'Pick what the problem is.',
      customer_text: "Paste or type the customer's words.",
    })
  })

  it('accepts a filled form', () => {
    expect(validateTicket(filled)).toEqual({})
  })

  it('refuses a category tickets do not take, blank words and overlong input', () => {
    expect(validateTicket({ ...filled, category: 'refused' }).category).toBeTruthy()
    expect(validateTicket({ ...filled, customer_text: '   ' }).customer_text).toBeTruthy()
    expect(validateTicket({ ...filled, customer_text: 'x'.repeat(2001) }).customer_text).toMatch(/2000/)
    expect(validateTicket({ ...filled, tracking_number: 'X'.repeat(41) }).tracking_number).toBeTruthy()
  })
})

describe('ticketBody', () => {
  it('sends the tracking number in capitals and the words trimmed', () => {
    expect(normalizeTracking(' trk-abc ')).toBe('TRK-ABC')
    expect(ticketBody(filled)).toEqual({ tracking_number: 'TRK-UV2BVW', category: 'damaged', customer_text: 'The glass is broken.' })
  })
})

describe('openCaseFor', () => {
  const rows = [
    { id: 89, tracking_number: 'TRK-UV2BVW' },
    { id: 83, tracking_number: 'TRK-3FF5TM' },
  ]

  it('finds the open case a ticket will join, ignoring case and spaces', () => {
    expect(openCaseFor(rows, ' trk-uv2bvw')).toEqual(rows[0])
  })

  it('finds nothing for another order, a blank field or no rows yet', () => {
    expect(openCaseFor(rows, 'TRK-NOPE00')).toBeNull()
    expect(openCaseFor(rows, '')).toBeNull()
    expect(openCaseFor(null, 'TRK-UV2BVW')).toBeNull()
  })
})

describe('sentimentSummary', () => {
  it('reads an analyzed ticket as the label, its share and the points', () => {
    const analyzed = { status: 'analyzed', label: 'negative', negativity: 0.94, points: 9, scores: { negative: 0.9379, neutral: 0.057, positive: 0.0051 } }
    expect(sentimentSummary(analyzed, true)).toEqual({ analyzed: true, text: "Negative 94%: 9 of 10 points for the customer's tone" })
  })

  it('says why a ticket is not analyzed', () => {
    expect(sentimentSummary({ status: 'failed' }, true).text).toMatch(/didn't answer/)
    expect(sentimentSummary({ status: 'none' }, false)).toEqual({ analyzed: false, text: 'Not analyzed: sentiment analysis is turned off.' })
    expect(sentimentSummary(null, true).text).toBe('Not analyzed yet.')
  })
})
