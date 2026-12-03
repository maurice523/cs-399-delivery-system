// Customer updates on the case page (GET .../draft, POST .../messages): the draft is built from the
// case at one version, edited, then logged as sent with that version. Nothing actually goes out.
// Pure functions, so they are easy to test.

export const UPDATE_MAX_DEFAULT = 1000 // message_schemas.MessageIn; the draft also says (max_length)

export function validateUpdate(text, maxLength = UPDATE_MAX_DEFAULT) {
  const body = text.trim()
  if (!body) return 'Write the update, or get a new draft.'
  if (body.length > maxLength) return `Keep it under ${maxLength} characters (it is ${body.length}).`
  return null
}

export function updateBody(text, version) {
  return { body: text.trim(), version }
}

// True when the case moved on since the draft was built: its wording may no longer match.
export function isStaleDraft(draft, latestVersion) {
  return Boolean(draft) && latestVersion != null && latestVersion > draft.version
}

// True when the person changed the drafted text.
export function isEdited(draft, text) {
  return Boolean(draft) && text !== draft.body
}

// "damaged.in_progress" -> "Damaged, in progress"; "delay.waiting.customer" -> "Delay, waiting, customer".
export function templateText(key) {
  if (!key) return ''
  const words = key.split('.').map((part) => part.replaceAll('_', ' '))
  const text = words.join(', ')
  return text[0].toUpperCase() + text.slice(1)
}

// Who made the change that left the draft behind: "You" for the person's own writes.
export function changedBy(name, user) {
  if (!name) return 'Someone'
  return user && name === user.name ? 'You' : name
}
