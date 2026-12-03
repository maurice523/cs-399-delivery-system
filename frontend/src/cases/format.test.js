import { describe, expect, it } from 'vitest'
import {
  ageHeaderFor,
  caseStatusText,
  chipText,
  deadlineInfo,
  formatDuration,
  hasQuote,
  ownerText,
  parseView,
  scoreBand,
  segmentLabel,
  sentimentScores,
  sentimentSource,
  typeLabel,
  viewsFor,
} from './format.js'

const sentiment = {
  key: 'cs_sentiment',
  label: 'Customer: negative 94%',
  points: 9,
  max: 10,
  detail: "Model negativity of the customer's words: 0.94, so 9 of 10 points.",
  text: "Second damaged delivery this month. I want a refund.",
  scores: { neutral: 0.057, positive: 0.0051, negative: 0.9379 },
}

describe('chipText', () => {
  it('reads label then points', () => {
    expect(chipText({ key: 'deadline', label: 'Overdue', points: 30 })).toBe('Overdue +30')
    expect(chipText({ key: 'delay', label: '1h 40m late', points: 8 })).toBe('1h 40m late +8')
    expect(chipText(sentiment)).toBe('Customer: negative 94% +9')
  })
})

describe('sentiment factors', () => {
  it('only sentiment factors with words open a quote', () => {
    expect(hasQuote(sentiment)).toBe(true)
    expect(hasQuote({ key: 'driver_sentiment', label: 'No driver message', points: 0, text: null })).toBe(false)
    expect(hasQuote({ key: 'segment', label: 'Key account', points: 15, text: 'x' })).toBe(false)
  })

  it('lists every label, highest first, as whole percentages', () => {
    expect(sentimentScores(sentiment)).toEqual([
      { label: 'negative', score: 0.9379, percent: 94 },
      { label: 'neutral', score: 0.057, percent: 6 },
      { label: 'positive', score: 0.0051, percent: 1 },
    ])
  })

  it('has no scores before the words are analyzed', () => {
    expect(sentimentScores({ ...sentiment, scores: null })).toEqual([])
  })

  it('says whose words they are', () => {
    expect(sentimentSource(sentiment)).toBe("Customer's words")
    expect(sentimentSource({ ...sentiment, key: 'driver_sentiment' })).toBe("Driver's message")
  })
})

describe('formatDuration', () => {
  it('matches the short form the backend uses', () => {
    expect(formatDuration(0)).toBe('0m')
    expect(formatDuration(52)).toBe('52m')
    expect(formatDuration(60)).toBe('1h')
    expect(formatDuration(100)).toBe('1h 40m')
    expect(formatDuration(1440)).toBe('1d')
    expect(formatDuration(3060)).toBe('2d 3h')
    expect(formatDuration(-90)).toBe('1h 30m')
  })
})

describe('deadlineInfo', () => {
  const now = Date.parse('2026-12-01T20:00:00Z')
  const row = (promised_by, status = 'open') => ({ promised_by, status })

  it('counts down to the deadline', () => {
    expect(deadlineInfo(row('2026-12-01T22:59:00Z'), now)).toEqual({ relative: 'Due in 2h 59m', overdue: false })
  })

  it('says how long ago it passed', () => {
    expect(deadlineInfo(row('2026-12-01T17:00:00Z'), now)).toEqual({ relative: 'Overdue 3h', overdue: true })
  })

  it('says due now in the last minute', () => {
    expect(deadlineInfo(row('2026-12-01T19:59:30Z'), now)).toEqual({ relative: 'Due now', overdue: true })
  })

  it('handles orders with no deadline', () => {
    expect(deadlineInfo(row(null), now)).toEqual({ relative: 'No deadline', overdue: false })
  })

  it('stops counting once the case is resolved', () => {
    expect(deadlineInfo(row('2026-12-01T17:00:00Z', 'resolved'), now)).toEqual({ relative: null, overdue: false })
  })
})

describe('row words', () => {
  it('names types, segments and owners', () => {
    expect(typeLabel('missed_pickup')).toBe('Missed pickup')
    expect(segmentLabel('key_account')).toBe('Key account')
    expect(segmentLabel(null)).toBe('No segment')
    expect(ownerText({ owner: { id: 2, name: 'Dana Whitfield' } })).toBe('Dana Whitfield')
    expect(ownerText({ owner: null })).toBe('Unassigned')
  })

  it('spells out the status, with who a case waits on and how it ended', () => {
    expect(caseStatusText({ status: 'open' })).toBe('Open')
    expect(caseStatusText({ status: 'in_progress' })).toBe('In progress')
    expect(caseStatusText({ status: 'waiting', waiting_on: 'carrier' })).toBe('Waiting on carrier')
    expect(caseStatusText({ status: 'resolved', outcome: 'returned_to_sender' })).toBe('Resolved: returned to sender')
  })

  it('bands scores for colour', () => {
    expect([84, 70, 69, 40, 39, 0].map(scoreBand)).toEqual(['high', 'high', 'medium', 'medium', 'low', 'low'])
  })
})

describe('views', () => {
  it('has the five queue views, and hides Mine from customer service (they never own a case)', () => {
    expect(viewsFor('dispatcher').map((v) => v.key)).toEqual(['mine', 'unassigned', 'all_open', 'waiting', 'resolved_today'])
    expect(viewsFor('customer_service').map((v) => v.key)).toEqual(['unassigned', 'all_open', 'waiting', 'resolved_today'])
  })

  it('falls back to All open for a missing or unknown view', () => {
    expect(parseView('waiting', 'dispatcher')).toBe('waiting')
    expect(parseView(null, 'dispatcher')).toBe('all_open')
    expect(parseView('everything', 'manager')).toBe('all_open')
    expect(parseView('mine', 'customer_service')).toBe('all_open')
  })
})

describe('ageHeaderFor', () => {
  it('says "Open for" once a resolved case is in the table', () => {
    expect(ageHeaderFor([{ status: 'open' }, { status: 'in_progress' }])).toBe('Age')
    expect(ageHeaderFor([{ status: 'open' }, { status: 'resolved' }])).toBe('Open for')
    expect(ageHeaderFor([{ status: 'resolved' }])).toBe('Open for')
    expect(ageHeaderFor([])).toBe('Age')
    expect(ageHeaderFor(null)).toBe('Age')
  })
})
