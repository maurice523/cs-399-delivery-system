// The manager's dashboard (GET /api/analytics/summary) and its drill-down
// (GET /api/analytics/cases?<filter>): numbers in words, filters as query strings, and the
// weekday x time-of-day grid. Pure functions, so they are easy to test.

import { formatDuration } from './format.js'
import { CASE_STATUS_LABELS, OUTCOME_LABELS, SEGMENT_LABELS, TYPE_LABELS } from './labels.js'

export const RANGES = [7, 30]
export const DEFAULT_RANGE = 30

export function parseRange(value) {
  const days = Number(value)
  return RANGES.includes(days) ? days : DEFAULT_RANGE
}

// The query parameters GET /api/analytics/cases takes, in a fixed order so a filter always gives
// the same URL. Every tile, bar and cell of the summary carries one of these as `filter`.
export const FILTER_KEYS = [
  'days',
  'resolved_days',
  'status',
  'type',
  'outcome',
  'carrier_id',
  'route',
  'city',
  'state',
  'segment',
  'weekday',
  'daypart',
  'min_age_hours',
  'max_age_hours',
]
const NUMBER_KEYS = new Set(['days', 'resolved_days', 'carrier_id', 'weekday', 'min_age_hours', 'max_age_hours'])

export function filterToQuery(filter) {
  const params = new URLSearchParams()
  for (const key of FILTER_KEYS) {
    const value = filter?.[key]
    if (value === null || value === undefined || value === '') continue
    params.set(key, String(value))
  }
  return params.toString()
}

// Back from the drill-down page's URL. Unknown keys (and the page's own `label`) are left out.
export function queryToFilter(params) {
  const filter = {}
  for (const key of FILTER_KEYS) {
    const raw = params.get(key)
    if (raw === null || raw === '') continue
    if (NUMBER_KEYS.has(key)) {
      const number = Number(raw)
      if (Number.isFinite(number)) filter[key] = number
    } else filter[key] = raw
  }
  return filter
}

// The drill-down page for a filter. `label` is what was clicked, shown as the page's title.
export function drillPath(filter, label) {
  const query = filterToQuery(filter)
  const params = new URLSearchParams(query)
  if (label) params.set('label', label)
  return `/dashboard/cases?${params.toString()}`
}

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const DAYPARTS = { night: 'night (0–6)', morning: 'morning (6–12)', afternoon: 'afternoon (12–18)', evening: 'evening (18–24)' }

function daysText(days, verb) {
  if (days === 1) return `${verb} today`
  return `${verb} in the last ${days} days`
}

// A filter in words, one phrase per part: ["Missed pickup", "carrier #3", "on Fridays", ...].
// `carriers` maps id -> name when known.
export function describeFilter(filter, carriers = {}) {
  const parts = []
  if (filter.type) parts.push(TYPE_LABELS[filter.type] ?? filter.type)
  if (filter.status === 'unresolved') parts.push('not resolved')
  else if (filter.status) parts.push(CASE_STATUS_LABELS[filter.status]?.toLowerCase() ?? filter.status)
  if (filter.outcome) parts.push(`resolved as ${(OUTCOME_LABELS[filter.outcome] ?? filter.outcome).toLowerCase()}`)
  if (filter.carrier_id != null) parts.push(carriers[filter.carrier_id] ?? `carrier #${filter.carrier_id}`)
  if (filter.route) parts.push(filter.route === 'none' ? 'no route' : `route ${filter.route}`)
  if (filter.city) parts.push(filter.state && filter.state !== 'none' ? `${filter.city}, ${filter.state}` : filter.city)
  else if (filter.state) parts.push(filter.state === 'none' ? 'no state' : filter.state)
  if (filter.segment) parts.push(filter.segment === 'none' ? 'no customer on file' : SEGMENT_LABELS[filter.segment] ?? filter.segment)
  if (filter.weekday != null) parts.push(`on ${WEEKDAYS[filter.weekday] ?? filter.weekday}s`)
  if (filter.daypart) parts.push(`in the ${DAYPARTS[filter.daypart] ?? filter.daypart}`)
  if (filter.min_age_hours != null && filter.max_age_hours != null) parts.push(`open ${filter.min_age_hours}–${filter.max_age_hours}h`)
  else if (filter.min_age_hours) parts.push(`open ${filter.min_age_hours}h or more`)
  else if (filter.max_age_hours != null) parts.push(`open under ${filter.max_age_hours}h`)
  if (filter.days) parts.push(daysText(filter.days, 'detected'))
  if (filter.resolved_days) parts.push(daysText(filter.resolved_days, 'resolved'))
  return parts
}

// --- Numbers in words ---------------------------------------------------------------------------

export function formatNumber(value) {
  return value == null ? '–' : value.toLocaleString('en-US')
}

// "53.6 per 100". No deliveries means no rate.
export function formatRate(rate) {
  if (rate == null) return 'no deliveries'
  return `${rate.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} per 100`
}

// "15 cases in 28 deliveries": the counts behind every rate.
export function countsText({ exceptions, deliveries }) {
  return `${plural(exceptions, 'case')} in ${plural(deliveries, 'delivery', 'deliveries')}`
}

export function plural(count, one, many = `${one}s`) {
  return `${formatNumber(count)} ${count === 1 ? one : many}`
}

export function formatMinutes(minutes) {
  return minutes == null ? '–' : formatDuration(minutes)
}

export function formatShare(percent) {
  return `${percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}%`
}

// "63.2× elsewhere": how many times the rest's rate. None in the rest: "none elsewhere".
export function formatRatio(ratio) {
  return ratio == null ? 'none elsewhere' : `${ratio.toLocaleString('en-US', { maximumFractionDigits: 1 })}×`
}

// Bar length as a share of the longest bar, 0-100.
export function barPercent(value, max) {
  if (!value || !max) return 0
  return Math.max(0, Math.min(100, (value / max) * 100))
}

// --- The heatmap ----------------------------------------------------------------------------------

export const HEAT_STEPS = 5

// Which of the HEAT_STEPS shades a cell gets (0 = empty, no fill).
export function heatStep(value, max, steps = HEAT_STEPS) {
  if (!value || value <= 0 || !max) return 0
  return Math.min(steps, Math.max(1, Math.ceil((value / max) * steps)))
}

// The legend: the value range each shade covers, for values up to `max` (counts by default;
// decimals = 1 for rates). Matches heatStep: a value v gets step ceil(v / max * steps).
export function heatLegend(max, { steps = HEAT_STEPS, decimals = 0 } = {}) {
  if (!max) return []
  const unit = 10 ** -decimals
  const round = (value) => Math.round(value / unit) * unit
  const legend = []
  let low = unit
  for (let step = 1; step <= steps; step += 1) {
    const exact = (step / steps) * max
    const high = decimals ? round(exact) : Math.floor(exact)
    if (high >= low - unit / 2) {
      legend.push({ step, low: Number(low.toFixed(decimals)), high: Number(high.toFixed(decimals)) })
      low = high + unit
    }
  }
  return legend
}

// What the timing grid can show: every case, one type (all carriers), or one type and carrier.
export function timingOptions(timing) {
  const types = new Map()
  const pairs = new Map()
  for (const cell of timing.cells) {
    types.set(cell.type, cell.type_label)
    if (cell.carrier) {
      pairs.set(`${cell.type}|${cell.carrier.id}`, {
        key: `pair:${cell.type}:${cell.carrier.id}`,
        label: `${cell.type_label} · ${cell.carrier.name}`,
        exceptions: (pairs.get(`${cell.type}|${cell.carrier.id}`)?.exceptions ?? 0) + cell.exceptions,
      })
    }
  }
  return [
    { key: 'all', label: 'All exceptions' },
    ...[...types].map(([type, label]) => ({ key: `type:${type}`, label: `${label} (all carriers)` })),
    ...[...pairs.values()].sort((a, b) => b.exceptions - a.exceptions).map(({ key, label }) => ({ key, label })),
  ]
}

function parseSelection(selection) {
  const [kind, type, carrier] = (selection ?? 'all').split(':')
  if (kind === 'type' && type) return { type, carrierId: null }
  if (kind === 'pair' && type && carrier) return { type, carrierId: Number(carrier) }
  return { type: null, carrierId: null }
}

// The weekday x time-of-day grid for one selection: case counts summed over the matching cells,
// each cell with the filter that lists its cases. Only a single type and carrier has a rate
// (the backend measures each cell against that carrier's deliveries on that weekday).
export function timingGrid(timing, selection, days) {
  const { type, carrierId } = parseSelection(selection)
  const single = type !== null && carrierId !== null
  const sums = new Map()
  for (const cell of timing.cells) {
    if (type && cell.type !== type) continue
    if (carrierId !== null && cell.carrier?.id !== carrierId) continue
    const key = `${cell.weekday}|${cell.daypart}`
    const sum = sums.get(key) ?? { exceptions: 0, deliveries: null, rate: null, small: false }
    sum.exceptions += cell.exceptions
    if (single) {
      sum.deliveries = cell.deliveries
      sum.rate = cell.rate_per_100
      sum.small = cell.small_sample
    }
    sums.set(key, sum)
  }
  let max = 0
  const rows = timing.weekdays.map((weekday) => ({
    weekday: weekday.weekday,
    label: weekday.label,
    cells: timing.dayparts.map((daypart) => {
      const sum = sums.get(`${weekday.weekday}|${daypart.key}`) ?? { exceptions: 0, deliveries: null, rate: null, small: false }
      max = Math.max(max, sum.exceptions)
      const filter = { days, weekday: weekday.weekday, daypart: daypart.key }
      if (type) filter.type = type
      if (carrierId !== null) filter.carrier_id = carrierId
      return { daypart: daypart.key, label: daypart.label, ...sum, filter }
    }),
  }))
  return { rows, max, hasRate: single }
}

const DAYPART_ABBREVIATIONS = { Night: 'Night', Morning: 'Morn.', Afternoon: 'Aft.', Evening: 'Eve.' }

// A time-of-day column's header on a phone, on two lines: "Afternoon (12–18)" -> "Aft.\n12–18".
export function daypartShort(label) {
  const match = /^(\S+)\s*\((.+)\)$/.exec(label ?? '')
  if (!match) return label
  return `${DAYPART_ABBREVIATIONS[match[1]] ?? match[1]}\n${match[2]}`
}

// carrier id -> name, from everything in the summary that names a carrier.
export function carrierNames(summary) {
  const names = {}
  for (const row of summary?.causes?.by_carrier ?? []) if (row.carrier) names[row.carrier.id] = row.carrier.name
  return names
}

// The drill-down's carrier filter names an id; its rows (all on that carrier) carry the name.
// { id: name } for describeFilter, or {} when there is no carrier filter or no row to read it from.
export function carrierFromRows(filter, rows) {
  if (filter.carrier_id == null) return {}
  const name = rows?.find((row) => row.route?.carrier)?.route.carrier
  return name ? { [filter.carrier_id]: name } : {}
}
