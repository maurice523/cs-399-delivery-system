import { describe, expect, it } from 'vitest'
import { ApiError } from '../api.js'
import { conflictFrom, editingVersion, hasNewerVersion, newestCase } from './conflict.js'

// The 409 body the backend sends for a stale case write (workspace.py).
const conflictBody = {
  detail: 'Dana Whitfield updated this case 12s ago. Reload to see it.',
  code: 'version_conflict',
  conflict: {
    exception_id: 85,
    your_version: 3,
    current_version: 4,
    updated_at: '2026-12-03T14:27:43Z',
    seconds_ago: 12,
    updated_by: { kind: 'staff', id: 2, name: 'Dana Whitfield', role: 'dispatcher' },
    last_action: { action_type: 'called_customer', note: 'Left a voicemail.' },
  },
}

describe('conflictFrom', () => {
  it('reads who changed the case, and when, from a version conflict', () => {
    const error = new ApiError(409, conflictBody.detail, conflictBody)
    expect(conflictFrom(error)).toEqual({
      message: 'Dana Whitfield updated this case 12s ago. Reload to see it.',
      yourVersion: 3,
      currentVersion: 4,
      updatedBy: 'Dana Whitfield',
      secondsAgo: 12,
    })
  })

  it('ignores every other error, including other 409s', () => {
    expect(conflictFrom(new ApiError(409, 'Taken', { detail: 'Taken', code: 'guard' }))).toBeNull()
    expect(conflictFrom(new ApiError(422, 'Bad', { detail: 'Bad' }))).toBeNull()
    expect(conflictFrom(new ApiError(0, 'Offline'))).toBeNull()
    expect(conflictFrom(null)).toBeNull()
  })
})

describe('newestCase', () => {
  const at = (version, generated_at) => ({ id: 85, version, generated_at })

  it('prefers the higher version, whichever arrived last', () => {
    const polled = at(3, '2026-12-03T14:00:05Z')
    const written = at(4, '2026-12-03T14:00:01Z')
    expect(newestCase(polled, written)).toBe(written)
    expect(newestCase(written, polled)).toBe(written)
  })

  it('prefers the later read on the same version (a sentiment result bumps no version)', () => {
    const earlier = at(4, '2026-12-03T14:00:01Z')
    const later = at(4, '2026-12-03T14:00:04Z')
    expect(newestCase(earlier, later)).toBe(later)
    expect(newestCase(later, earlier)).toBe(later)
  })

  it('takes whichever exists', () => {
    const one = at(1, '2026-12-03T14:00:01Z')
    expect(newestCase(null, one)).toBe(one)
    expect(newestCase(one, null)).toBe(one)
    expect(newestCase(null, null)).toBeNull()
  })
})

describe('editing versions', () => {
  it('follows the page until someone starts typing, then holds', () => {
    expect(editingVersion({ dirty: false, baseVersion: null, latestVersion: 5 })).toBe(5)
    expect(editingVersion({ dirty: false, baseVersion: 3, latestVersion: 5 })).toBe(5)
    expect(editingVersion({ dirty: true, baseVersion: 3, latestVersion: 5 })).toBe(3)
  })

  it('flags a newer version only while there is unsaved input', () => {
    expect(hasNewerVersion({ dirty: true, baseVersion: 3, latestVersion: 4 })).toBe(true)
    expect(hasNewerVersion({ dirty: true, baseVersion: 4, latestVersion: 4 })).toBe(false)
    expect(hasNewerVersion({ dirty: false, baseVersion: 3, latestVersion: 4 })).toBe(false)
    expect(hasNewerVersion({ dirty: true, baseVersion: null, latestVersion: 4 })).toBe(false)
  })
})
