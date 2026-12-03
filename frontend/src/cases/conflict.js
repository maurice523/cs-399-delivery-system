// Optimistic locking on the case page. Every write sends the version the person was looking at when
// they started editing; the backend answers 409 `version_conflict` when the case moved on since.

// The 409 body's conflict, or null for any other error.
export function conflictFrom(error) {
  if (!error || error.status !== 409 || error.code !== 'version_conflict') return null
  const info = error.body?.conflict ?? {}
  return {
    message: error.message,
    yourVersion: info.your_version ?? null,
    currentVersion: info.current_version ?? null,
    updatedBy: info.updated_by?.name ?? null,
    secondsAgo: info.seconds_ago ?? null,
  }
}

// Two copies of the case (the 3-second poll, and the reply to a write or reload): the newer one wins.
// A higher version is newer; on the same version (a sentiment result changes no version) the later read.
export function newestCase(a, b) {
  if (!a) return b ?? null
  if (!b) return a
  if (a.version !== b.version) return a.version > b.version ? a : b
  return Date.parse(b.generated_at) >= Date.parse(a.generated_at) ? b : a
}

// The version a write sends. While the form is untouched it follows the page; once someone starts
// typing it stays at the version they started from, so a change underneath them gives a 409
// instead of being silently overwritten.
export function editingVersion({ dirty, baseVersion, latestVersion }) {
  return dirty && baseVersion != null ? baseVersion : latestVersion
}

// True when someone else's change arrived while this person has unsaved input.
export function hasNewerVersion({ dirty, baseVersion, latestVersion }) {
  return Boolean(dirty) && baseVersion != null && latestVersion > baseVersion
}
