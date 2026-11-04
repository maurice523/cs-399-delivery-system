// Putting the transcribed text into the reason box.

export const MAX_REASON_LENGTH = 500 // the API accepts at most this many characters

const isHighSurrogate = (code) => code >= 0xd800 && code <= 0xdbff

/**
 * Adds `heard` after whatever is already in the box.
 * Returns { text, caret, cut, added }: the new box content, where the cursor goes,
 * whether the text had to be shortened to fit, and whether anything was added at all.
 */
export function appendTranscript(existing, heard, max = MAX_REASON_LENGTH) {
  const addition = heard.replace(/\s+/g, ' ').trim()
  if (!addition) return { text: existing, caret: existing.length, cut: false, added: false }

  const base = existing.trimEnd()
  const joined = base ? `${base} ${addition}` : addition
  if (joined.length <= max) return { text: joined, caret: joined.length, cut: false, added: true }

  let text = joined.slice(0, max)
  if (isHighSurrogate(text.charCodeAt(text.length - 1))) text = text.slice(0, -1) // don't split an emoji
  text = text.trimEnd()
  return { text, caret: text.length, cut: true, added: text.length > base.length }
}
