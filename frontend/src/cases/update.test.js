import { describe, expect, it } from 'vitest'
import { changedBy, isEdited, isStaleDraft, templateText, updateBody, validateUpdate } from './update.js'

describe('validateUpdate', () => {
  it('needs some text, within the limit', () => {
    expect(validateUpdate('Hi Joanna, your order is on its way.')).toBeNull()
    expect(validateUpdate('   ')).toBe('Write the update, or get a new draft.')
    expect(validateUpdate('x'.repeat(1001))).toBe('Keep it under 1000 characters (it is 1001).')
    expect(validateUpdate(`  ${'x'.repeat(20)}  `, 20)).toBeNull() // trimmed first
  })
})

describe('updateBody', () => {
  it('sends the trimmed text with the version the draft came from', () => {
    expect(updateBody('  Hello.\n', 3)).toEqual({ body: 'Hello.', version: 3 })
  })
})

describe('drafts', () => {
  const draft = { body: 'Hi Joanna,', version: 3 }

  it('is stale once the case moved past the version it was built from', () => {
    expect(isStaleDraft(draft, 3)).toBe(false)
    expect(isStaleDraft(draft, 4)).toBe(true)
    expect(isStaleDraft(null, 4)).toBe(false)
  })

  it('knows when the text was edited', () => {
    expect(isEdited(draft, 'Hi Joanna,')).toBe(false)
    expect(isEdited(draft, 'Hi Joanna!')).toBe(true)
    expect(isEdited(null, 'x')).toBe(false)
  })

  it('names the template in words', () => {
    expect(templateText('damaged.in_progress')).toBe('Damaged, in progress')
    expect(templateText('refused.resolved.returned_to_sender')).toBe('Refused, resolved, returned to sender')
    expect(templateText('')).toBe('')
  })

  it('says "You" for the person\'s own change', () => {
    expect(changedBy('Dana Whitfield', { name: 'Dana Whitfield' })).toBe('You')
    expect(changedBy('Marcus Lee', { name: 'Dana Whitfield' })).toBe('Marcus Lee')
    expect(changedBy(null, { name: 'Dana Whitfield' })).toBe('Someone')
  })
})
