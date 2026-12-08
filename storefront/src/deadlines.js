// Delivery deadline choices. Routewise works in US Eastern time, so the presets are too,
// whatever time zone the shopper's browser is in.

const ZONE = 'America/New_York'
const PROMISE_HOUR = 17 // 5 PM, the same as the API's default

const partsFormat = new Intl.DateTimeFormat('en-US', {
  timeZone: ZONE,
  hourCycle: 'h23',
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: 'numeric',
  minute: 'numeric',
  second: 'numeric',
  weekday: 'short',
})

/** The Eastern wall clock at `date`: { year, month (1-12), day, hour, minute, weekday (0 = Sunday) }. */
export function easternParts(date) {
  const parts = Object.fromEntries(partsFormat.formatToParts(date).map((p) => [p.type, p.value]))
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
    second: Number(parts.second),
    weekday: ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(parts.weekday),
  }
}

/** The instant when the Eastern wall clock reads year-month-day hour:minute. */
export function easternTime(year, month, day, hour, minute = 0) {
  const wall = Date.UTC(year, month - 1, day, hour, minute)
  let guess = wall
  for (let i = 0; i < 2; i++) {
    const p = easternParts(new Date(guess))
    const shown = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second)
    guess += wall - shown
  }
  return new Date(guess)
}

/** 5 PM Eastern on the next weekday after `now` (holidays are not modelled), as the API does by default. */
export function nextBusinessDay5pm(now) {
  const today = easternParts(now)
  // Walk calendar days in UTC, which has no DST, then read the weekday from the date itself.
  const day = new Date(Date.UTC(today.year, today.month - 1, today.day))
  do day.setUTCDate(day.getUTCDate() + 1)
  while (day.getUTCDay() === 0 || day.getUTCDay() === 6)
  return easternTime(day.getUTCFullYear(), day.getUTCMonth() + 1, day.getUTCDate(), PROMISE_HOUR)
}

/** 5 PM Eastern today, or null once it is less than half an hour away (too tight to offer). */
export function today5pm(now) {
  const today = easternParts(now)
  const deadline = easternTime(today.year, today.month, today.day, PROMISE_HOUR)
  return deadline - now >= 30 * 60 * 1000 ? deadline : null
}

/**
 * The quick choices shown in the form. `at` is the deadline, or null for the default (the API picks it).
 * "Today by 5 PM" is left out once 5 PM is too close.
 */
export function deadlinePresets(now = new Date()) {
  const presets = [
    { id: 'default', label: 'Next business day, 5 PM', at: null, shows: nextBusinessDay5pm(now) },
    { id: 'in2h', label: 'In 2 hours', at: new Date(now.getTime() + 2 * 60 * 60 * 1000) },
  ]
  const fivePm = today5pm(now)
  if (fivePm) presets.push({ id: 'today5pm', label: 'Today by 5 PM', at: fivePm })
  return presets
}

// How far ahead a deadline may be: the API turns down anything later (schemas.MAX_PROMISE_DAYS).
export const MAX_DAYS = 30
const DAY_MS = 24 * 60 * 60 * 1000

/** The latest deadline the API takes, as of `now`. */
export function latestDeadline(now = new Date()) {
  return new Date(now.getTime() + MAX_DAYS * DAY_MS)
}

/** Problem with a custom deadline typed into a datetime-local field (browser time), or null. */
export function checkCustomDeadline(value, now = new Date()) {
  if (!value) return 'Pick a date and time.'
  const at = new Date(value)
  if (Number.isNaN(at.getTime())) return 'Pick a date and time.'
  if (at.getTime() <= now.getTime() + 5 * 60 * 1000) return 'Pick a time at least 5 minutes from now.'
  // A minute of slack, so a time picked right at the limit isn't refused by the time it arrives.
  if (at.getTime() > latestDeadline(now).getTime() - 60 * 1000) return `Pick a time within ${MAX_DAYS} days.`
  return null
}

const showFormat = new Intl.DateTimeFormat('en-US', {
  timeZone: ZONE,
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

/** "Fri, Dec 4, 5:00 PM ET". */
export function showEastern(date) {
  return `${showFormat.format(date)} ET`
}

/** The value a datetime-local input wants for `date`, in the browser's own time zone. */
export function toLocalInput(date) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
