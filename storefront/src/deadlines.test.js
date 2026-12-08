import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  checkCustomDeadline,
  deadlinePresets,
  easternParts,
  easternTime,
  latestDeadline,
  nextBusinessDay5pm,
  today5pm,
} from './deadlines.js'

const at = (iso) => new Date(iso)

test('easternTime handles winter (EST) and summer (EDT)', () => {
  assert.equal(easternTime(2026, 12, 3, 17).toISOString(), '2026-12-03T22:00:00.000Z')
  assert.equal(easternTime(2026, 7, 1, 17).toISOString(), '2026-07-01T21:00:00.000Z')
})

test('easternParts reads the Eastern wall clock, not UTC', () => {
  const p = easternParts(at('2026-12-04T03:30:00Z')) // 10:30 PM Thursday in New York
  assert.deepEqual([p.year, p.month, p.day, p.hour, p.minute, p.weekday], [2026, 12, 3, 22, 30, 4])
})

test('next business day skips the weekend, like the API', () => {
  assert.equal(nextBusinessDay5pm(at('2026-12-03T15:00:00Z')).toISOString(), '2026-12-04T22:00:00.000Z') // Thu -> Fri
  assert.equal(nextBusinessDay5pm(at('2026-12-04T15:00:00Z')).toISOString(), '2026-12-07T22:00:00.000Z') // Fri -> Mon
  assert.equal(nextBusinessDay5pm(at('2026-12-06T15:00:00Z')).toISOString(), '2026-12-07T22:00:00.000Z') // Sun -> Mon
  // Late Thursday evening in New York is already Friday in UTC: still Friday's deadline.
  assert.equal(nextBusinessDay5pm(at('2026-12-04T03:30:00Z')).toISOString(), '2026-12-04T22:00:00.000Z')
})

test('today by 5 PM only while it is at least half an hour away', () => {
  assert.equal(today5pm(at('2026-12-03T15:00:00Z')).toISOString(), '2026-12-03T22:00:00.000Z') // 10 AM
  assert.equal(today5pm(at('2026-12-03T21:40:00Z')), null) // 4:40 PM
  assert.equal(today5pm(at('2026-12-03T23:00:00Z')), null) // 6 PM
})

test('presets: default sends nothing, 2 hours is exact, 5 PM comes and goes', () => {
  const morning = at('2026-12-03T15:00:00Z')
  const presets = deadlinePresets(morning)
  assert.deepEqual(presets.map((p) => p.id), ['default', 'in2h', 'today5pm'])
  assert.equal(presets[0].at, null)
  assert.equal(presets[0].shows.toISOString(), '2026-12-04T22:00:00.000Z')
  assert.equal(presets[1].at.toISOString(), '2026-12-03T17:00:00.000Z')
  assert.deepEqual(deadlinePresets(at('2026-12-03T23:00:00Z')).map((p) => p.id), ['default', 'in2h'])
})

test('a custom deadline must be a real time in the future', () => {
  const now = at('2026-12-03T15:00:00Z')
  assert.match(checkCustomDeadline('', now), /Pick a date/)
  assert.match(checkCustomDeadline('not a date', now), /Pick a date/)
  assert.match(checkCustomDeadline('2026-12-03T15:01:00Z', now), /at least 5 minutes/)
  assert.match(checkCustomDeadline('2020-01-01T10:00:00Z', now), /at least 5 minutes/)
  assert.equal(checkCustomDeadline('2026-12-03T18:00:00Z', now), null)
})

test('a custom deadline must be within 30 days, like the API', () => {
  const now = at('2026-12-03T15:00:00Z')
  assert.equal(latestDeadline(now).toISOString(), '2027-01-02T15:00:00.000Z')
  assert.equal(checkCustomDeadline('2027-01-02T14:00:00Z', now), null) // 29 days 23 hours
  assert.match(checkCustomDeadline('2027-01-02T15:00:00Z', now), /within 30 days/)
  assert.match(checkCustomDeadline('2027-03-01T15:00:00Z', now), /within 30 days/)
})

test('every preset is within the 30-day bound, whatever the day', () => {
  for (let day = 0; day < 14; day++) {
    const now = new Date(Date.UTC(2026, 11, 1 + day, 3 + day))
    for (const p of deadlinePresets(now)) {
      const when = p.at || p.shows
      assert.ok(when > now && when <= latestDeadline(now), `${p.id} on ${now.toISOString()}`)
    }
  }
})
