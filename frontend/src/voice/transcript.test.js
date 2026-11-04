import { describe, expect, it } from 'vitest'
import { appendTranscript, MAX_REASON_LENGTH } from './transcript.js'

describe('appendTranscript', () => {
  it('fills an empty box', () => {
    expect(appendTranscript('', 'Nobody was home.')).toEqual({ text: 'Nobody was home.', caret: 16, cut: false, added: true })
  })

  it('adds after what the driver already typed, with one space between', () => {
    expect(appendTranscript('Gate locked.', 'Nobody home.').text).toBe('Gate locked. Nobody home.')
  })

  it('does not double the space when the box already ends with whitespace', () => {
    expect(appendTranscript('Gate locked.  \n', 'Nobody home.').text).toBe('Gate locked. Nobody home.')
  })

  it('tidies the transcript: outer spaces and line breaks become single spaces', () => {
    expect(appendTranscript('', '  I knocked\ntwice   and left a note.  ').text).toBe('I knocked twice and left a note.')
  })

  it('puts the cursor at the end of the new text', () => {
    const { text, caret } = appendTranscript('One.', 'Two.')
    expect(caret).toBe(text.length)
  })

  it('leaves the box alone when nothing was heard', () => {
    expect(appendTranscript('Typed already', '   ')).toEqual({ text: 'Typed already', caret: 13, cut: false, added: false })
  })

  it('accepts text that fits exactly', () => {
    const text = 'a'.repeat(MAX_REASON_LENGTH)
    expect(appendTranscript('', text)).toMatchObject({ text, cut: false })
  })

  it('cuts to 500 characters and says so', () => {
    const result = appendTranscript('', 'word '.repeat(200))
    expect(result.cut).toBe(true)
    expect(result.text.length).toBeLessThanOrEqual(MAX_REASON_LENGTH)
    expect(result.text.length).toBeGreaterThan(MAX_REASON_LENGTH - 5)
    expect(result.caret).toBe(result.text.length)
  })

  it('cuts the new text, not what the driver typed', () => {
    const typed = 'T'.repeat(450)
    const result = appendTranscript(typed, 'x'.repeat(100))
    expect(result.text.startsWith(typed)).toBe(true)
    expect(result.text.length).toBe(MAX_REASON_LENGTH)
    expect(result).toMatchObject({ cut: true, added: true })
  })

  it('adds nothing, and says so, when the box is already full', () => {
    const typed = 'T'.repeat(MAX_REASON_LENGTH)
    expect(appendTranscript(typed, 'more')).toMatchObject({ text: typed, cut: true, added: false })
  })

  it('never ends on half of an emoji', () => {
    const result = appendTranscript('', 'a'.repeat(499) + '😀 and more')
    expect(result.cut).toBe(true)
    expect(result.text).toBe('a'.repeat(499))
  })

  it('does not leave trailing spaces after a cut', () => {
    const result = appendTranscript('', 'a'.repeat(499) + ' bbbb') // the 500th character is the space
    expect(result.text).toBe('a'.repeat(499))
  })

  it('accepts another limit', () => {
    expect(appendTranscript('', 'hello world', 5)).toMatchObject({ text: 'hello', cut: true })
  })
})
