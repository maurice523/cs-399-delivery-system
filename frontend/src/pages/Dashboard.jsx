import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import {
  RANGES,
  countsText,
  daypartShort,
  drillPath,
  formatMinutes,
  formatNumber,
  formatRate,
  formatRatio,
  formatShare,
  heatLegend,
  parseRange,
  plural,
  timingGrid,
  timingOptions,
} from '../cases/analytics.js'
import { BarList, ChartCard, HeatGrid, HeatLegend, StatTile } from '../components/charts.jsx'
import TopBar from '../components/TopBar.jsx'
import { updatedAt } from '../cases/format.js'
import { Banner } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

const CAUSE_VIEWS = [
  { key: 'by_carrier', label: 'Carrier', noun: 'carrier' },
  { key: 'by_route', label: 'Route', noun: 'route' },
  { key: 'by_city', label: 'City', noun: 'city' },
  { key: 'by_segment', label: 'Customer segment', noun: 'segment' },
  { key: 'type_carrier', label: 'Type × carrier', noun: 'type' },
]
const LONG_LIST = 10

function RangePicker({ days, onPick }) {
  return (
    <div className="segmented" role="group" aria-label="Date range">
      {RANGES.map((range) => (
        <button key={range} type="button" className="segment" aria-pressed={days === range} onClick={() => onPick(range)}>
          Last {range} days
        </button>
      ))}
    </div>
  )
}

function Headline({ summary }) {
  const h = summary.headline
  return (
    <ul className="stats" aria-label="Headline numbers">
      <StatTile label="Open now" value={formatNumber(h.open.value)} sub="every unresolved case" to={drillPath(h.open.filter, 'Open cases')} />
      <StatTile label="Opened today" value={formatNumber(h.opened_today.value)} sub="since midnight Eastern" to={drillPath(h.opened_today.filter, 'Opened today')} />
      <StatTile label="Resolved today" value={formatNumber(h.resolved_today.value)} sub="since midnight Eastern" to={drillPath(h.resolved_today.filter, 'Resolved today')} />
      <StatTile
        label="Median time to resolve"
        value={formatMinutes(h.median_resolve_minutes.value)}
        sub={`over ${plural(h.median_resolve_minutes.sample, 'resolved case')}`}
        to={drillPath(h.median_resolve_minutes.filter, `Resolved cases, last ${summary.range.days} days`)}
      />
      <StatTile label="Open over 8h" value={formatNumber(h.open_over_8h.value)} sub="unresolved, detected 8h+ ago" to={drillPath(h.open_over_8h.filter, 'Open more than 8 hours')} />
    </ul>
  )
}

function Highlights({ highlights }) {
  if (!highlights.length) {
    return (
      <section className="viz-card" aria-labelledby="highlights-title">
        <h2 id="highlights-title">What stands out</h2>
        <p className="muted viz-note">Nothing is far more common in one place than elsewhere in this range.</p>
      </section>
    )
  }
  return (
    <section className="viz-card highlights" aria-labelledby="highlights-title">
      <div className="viz-head">
        <h2 id="highlights-title">What stands out</h2>
      </div>
      <p className="muted viz-note">Exception types far more common in one place, or on one weekday, than everywhere else.</p>
      <ol className="highlight-list">
        {highlights.map((h) => (
          <li key={`${h.dimension}:${h.key}:${h.type}`}>
            <Link to={drillPath(h.filter, `${h.type_label}: ${h.label}`)} className="highlight-link">
              <span className="highlight-ratio">{formatRatio(h.ratio)}</span>
              <span className="highlight-text">
                <span className="highlight-title">
                  {h.type_label} · {h.label}
                </span>
                <span className="muted">
                  {formatRate(h.rate_per_100)} ({countsText(h)}) vs {formatRate(h.rest.rate_per_100)} elsewhere
                  {h.peak_daypart && ` · ${h.peak_daypart.count} of ${h.exceptions} in the ${h.peak_daypart.label.toLowerCase()}`}
                  {h.small_sample && ' · small sample'}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  )
}

function Aging({ aging }) {
  const rows = aging.buckets.map((b) => ({
    key: b.key,
    label: b.label,
    value: b.count,
    valueText: formatNumber(b.count),
    to: drillPath(b.filter, `Open cases, ${b.label.toLowerCase()} old`),
    tip: [plural(b.count, 'open case'), `${b.label} since detection`],
  }))
  return (
    <ChartCard
      id="aging"
      title="Open cases by age"
      note={`${plural(aging.total, 'open case')} now, by time since detection.`}
      table={{
        caption: 'Open cases by age',
        columns: ['Age', 'Open cases'],
        rows: rows.map((r) => ({ key: r.key, to: r.to, cells: [r.label, r.valueText] })),
      }}
    >
      <BarList rows={rows} label="Open cases by age" />
    </ChartCard>
  )
}

function topTypes(group) {
  return group.by_type
    .slice(0, 2)
    .map((t) => `${t.label} ${t.exceptions}`)
    .join(' · ')
}

function rateRow(group, title) {
  return {
    key: group.key,
    label: group.label,
    sub: [countsText(group), group.route ? group.carrier?.name : null, topTypes(group)].filter(Boolean).join(' · '),
    value: group.rate_per_100 ?? 0,
    valueText: formatRate(group.rate_per_100),
    flag: group.small_sample ? 'small sample' : null,
    faint: group.small_sample,
    to: drillPath(group.filter, `${title}: ${group.label}`),
    tip: [formatRate(group.rate_per_100), `${group.label}: ${countsText(group)}`, ...group.by_type.slice(0, 3).map((t) => `${t.label}: ${t.exceptions}`)],
  }
}

function GroupBars({ groups, view }) {
  const [showAll, setShowAll] = useState(false)
  const all = groups.map((g) => rateRow(g, `Exceptions by ${view.noun}`))
  const rows = showAll ? all : all.slice(0, LONG_LIST)
  const max = Math.max(0, ...all.map((r) => r.value))
  return (
    <>
      <BarList rows={rows} label={`Exceptions per 100 deliveries by ${view.noun}`} max={max} />
      {all.length > LONG_LIST && (
        <button type="button" className="btn btn-quiet btn-small show-all" onClick={() => setShowAll((v) => !v)} aria-expanded={showAll}>
          {showAll ? `Show the top ${LONG_LIST}` : `Show all ${all.length}`}
        </button>
      )}
    </>
  )
}

function typeCarrierMatrix(byType) {
  const carriers = []
  for (const row of byType) for (const bar of row.by_carrier) if (!carriers.some((c) => c.id === bar.carrier.id)) carriers.push(bar.carrier)
  const max = Math.max(0, ...byType.flatMap((row) => row.by_carrier.map((b) => b.rate_per_100 ?? 0)))
  const rows = byType.map((row) => ({
    key: row.type,
    label: row.label,
    cells: carriers.map((carrier) => {
      const bar = row.by_carrier.find((b) => b.carrier.id === carrier.id)
      const rate = bar?.rate_per_100 ?? 0
      return {
        key: carrier.id,
        value: bar?.exceptions ? rate : 0,
        text: rate.toFixed(1),
        to: bar ? drillPath(bar.filter, `${row.label}: ${carrier.name}`) : '',
        label: bar ? `${row.label}, ${carrier.name}: ${formatRate(bar.rate_per_100)}, ${countsText(bar)}` : `${row.label}, ${carrier.name}: none`,
        tip: bar ? [formatRate(bar.rate_per_100), `${row.label} · ${carrier.name}`, countsText(bar)] : [],
        counts: bar ? countsText(bar) : '',
      }
    }),
  }))
  return { carriers, rows, max }
}

function Causes({ causes }) {
  const [viewKey, setViewKey] = useState('by_carrier')
  const view = CAUSE_VIEWS.find((v) => v.key === viewKey)
  const matrix = viewKey === 'type_carrier' ? typeCarrierMatrix(causes.by_type) : null

  const table = matrix
    ? {
        caption: 'Exceptions per 100 deliveries, by type and carrier',
        columns: ['Type', ...matrix.carriers.map((c) => c.name)],
        rows: matrix.rows.map((r) => ({ key: r.key, cells: [r.label, ...r.cells.map((c) => (c.counts ? `${c.text} (${c.counts})` : '–'))] })),
      }
    : {
        caption: `Exceptions per 100 deliveries by ${view.noun}`,
        columns: [view.label, 'Per 100 deliveries', 'Cases', 'Deliveries', 'Most common'],
        rows: causes[viewKey].map((g) => ({
          key: g.key,
          to: drillPath(g.filter, `Exceptions by ${view.noun}: ${g.label}`),
          cells: [
            g.label,
            g.rate_per_100 == null ? '–' : g.rate_per_100.toFixed(1),
            formatNumber(g.exceptions),
            formatNumber(g.deliveries) + (g.small_sample ? ' (small sample)' : ''),
            topTypes(g) || '–',
          ],
        })),
      }

  return (
    <ChartCard
      id="causes"
      title="Recurring causes"
      className="viz-wide"
      note="Exceptions per 100 deliveries in the range, so a busy carrier or route doesn't look worse just for being busy. The counts behind each rate are shown beside it."
      table={table}
    >
      <div className="segmented segmented-sub" role="group" aria-label="Group causes by">
        {CAUSE_VIEWS.map((v) => (
          <button key={v.key} type="button" className="segment" aria-pressed={viewKey === v.key} onClick={() => setViewKey(v.key)}>
            {v.label}
          </button>
        ))}
      </div>
      {matrix ? (
        <>
          <HeatGrid
            caption="Exceptions per 100 deliveries, by type (rows) and carrier (columns)"
            rowHeader="Type"
            columns={matrix.carriers.map((c) => ({ key: c.id, label: c.name }))}
            rows={matrix.rows}
            max={matrix.max}
          />
          <HeatLegend legend={heatLegend(matrix.max, { decimals: 1 })} unit="Per 100 deliveries" />
        </>
      ) : (
        <GroupBars key={viewKey} groups={causes[viewKey]} view={view} />
      )}
    </ChartCard>
  )
}

function Timing({ timing, days }) {
  const options = timingOptions(timing)
  const [selection, setSelection] = useState('all')
  const current = options.some((o) => o.key === selection) ? selection : 'all'
  const grid = timingGrid(timing, current, days)
  const chosen = options.find((o) => o.key === current)
  const rows = grid.rows.map((row) => ({
    key: row.weekday,
    label: row.label,
    cells: row.cells.map((cell) => {
      const what = `${row.label} ${cell.label.toLowerCase()}`
      const rate = grid.hasRate && cell.exceptions ? `, ${formatRate(cell.rate)} of that weekday's deliveries` : ''
      return {
        key: cell.daypart,
        value: cell.exceptions,
        text: String(cell.exceptions),
        to: drillPath(cell.filter, `${chosen.label}: ${row.label}s, ${cell.label.toLowerCase()}`),
        label: `${what}: ${plural(cell.exceptions, 'case')}${rate}`,
        tip: [plural(cell.exceptions, 'case'), what, ...(grid.hasRate && cell.exceptions ? [`${formatRate(cell.rate)} (${plural(cell.deliveries, 'delivery', 'deliveries')} that weekday)`] : [])],
      }
    }),
  }))
  const table = {
    caption: `${chosen.label} by weekday and time of day`,
    columns: ['Weekday', ...timing.dayparts.map((d) => d.label)],
    rows: grid.rows.map((row) => ({ key: row.weekday, cells: [row.label, ...row.cells.map((c) => String(c.exceptions))] })),
  }
  return (
    <ChartCard
      id="timing"
      title="When exceptions are detected"
      className="viz-wide"
      note="Cases by weekday and time of day (Eastern). Pick a type and carrier to see a pattern on its own."
      table={table}
    >
      <div className="viz-controls">
        <label htmlFor="timing-pick">Show</label>
        <select id="timing-pick" value={current} onChange={(e) => setSelection(e.target.value)}>
          {options.map((o) => (
            <option key={o.key} value={o.key}>
              {o.label}
            </option>
          ))}
        </select>
      </div>
      <HeatGrid
        caption={`${chosen.label}: cases by weekday (rows) and time of day (columns)`}
        rowHeader="Weekday"
        columns={timing.dayparts.map((d) => ({ key: d.key, label: d.label, short: daypartShort(d.label) }))}
        rows={rows}
        max={grid.max}
      />
      <HeatLegend legend={heatLegend(grid.max)} unit="Cases" />
    </ChartCard>
  )
}

function Outcomes({ outcomes }) {
  const rows = outcomes.by_outcome.map((o) => ({
    key: o.outcome,
    label: o.label,
    sub: plural(o.count, 'case'),
    value: o.share,
    valueText: formatShare(o.share),
    to: drillPath(o.filter, `Resolved as ${o.label.toLowerCase()}`),
    tip: [formatShare(o.share), `${o.label}: ${plural(o.count, 'case')} of ${formatNumber(outcomes.resolved)}`],
  }))
  return (
    <ChartCard
      id="outcomes"
      title="How cases were resolved"
      note={`${plural(outcomes.resolved, 'case')} detected in the range are resolved; ${formatNumber(outcomes.unresolved)} are not yet.`}
      table={{
        caption: 'How cases were resolved',
        columns: ['Outcome', 'Share', 'Cases'],
        rows: rows.map((r) => ({ key: r.key, to: r.to, cells: [r.label, r.valueText, String(outcomes.by_outcome.find((o) => o.outcome === r.key).count)] })),
      }}
    >
      {rows.length ? <BarList rows={rows} label="Share of resolved cases by outcome" max={100} /> : <p className="muted">No resolved cases in this range.</p>}
    </ChartCard>
  )
}

function ResolveTimes({ outcomes }) {
  const rows = outcomes.by_type
    .filter((t) => t.median_resolve_minutes != null)
    .map((t) => ({
      key: t.type,
      label: t.label,
      sub: `${t.resolved} of ${plural(t.exceptions, 'case')} resolved · ${t.outcomes
        .slice(0, 2)
        .map((o) => `${o.label.toLowerCase()} ${o.count}`)
        .join(', ')}`,
      value: t.median_resolve_minutes,
      valueText: formatMinutes(t.median_resolve_minutes),
      to: drillPath(t.filter, `Resolved ${t.label.toLowerCase()} cases`),
      tip: [`${formatMinutes(t.median_resolve_minutes)} median`, `${t.label}: ${t.resolved} resolved`],
    }))
  return (
    <ChartCard
      id="resolve-times"
      title="Median time to resolve, by type"
      note="From detection to resolution, slowest first."
      table={{
        caption: 'Median time to resolve by type',
        columns: ['Type', 'Median', 'Resolved', 'Cases'],
        rows: outcomes.by_type.map((t) => ({
          key: t.type,
          to: drillPath(t.filter, `Resolved ${t.label.toLowerCase()} cases`),
          cells: [t.label, formatMinutes(t.median_resolve_minutes), String(t.resolved), String(t.exceptions)],
        })),
      }}
    >
      {rows.length ? <BarList rows={rows} label="Median time to resolve by type" /> : <p className="muted">No resolved cases in this range.</p>}
    </ChartCard>
  )
}

function shortDate(isoDate) {
  return new Date(`${isoDate}T12:00:00Z`).toLocaleDateString([], { month: 'short', day: 'numeric' })
}

export default function Dashboard() {
  const [params, setParams] = useSearchParams()
  const days = parseRange(params.get('days'))
  const { data, error, refresh } = usePolling(() => api(`/api/analytics/summary?days=${days}`), 30000)

  // A new range loads at once; the old numbers stay, dimmed, until it arrives.
  const shownDays = useRef(days)
  useEffect(() => {
    if (shownDays.current === days) return
    shownDays.current = days
    refresh()
  }, [days, refresh])

  const stale = data && data.range.days !== days

  return (
    <>
      <TopBar />
      <main className="page dashboard-page">
        <div className="queue-head">
          <h1>Dashboard</h1>
          {data && <p className="muted queue-updated">Updated {updatedAt(data.generated_at)}</p>}
        </div>
        <div className="filter-row">
          <RangePicker days={days} onPick={(range) => setParams({ days: String(range) })} />
          {data && (
            <p className="muted range-note">
              <Link to={drillPath(data.totals.filter, `All cases, last ${data.range.days} days`)}>{countsText(data.totals)}</Link> ·{' '}
              {formatRate(data.totals.rate_per_100)} · {shortDate(data.range.from_date)} to {shortDate(data.range.to_date)}, US Eastern
            </p>
          )}
        </div>

        {error && <Banner>{data ? `${error} Showing the last data we got.` : error}</Banner>}

        {!data ? (
          !error && <p className="page-note">Loading…</p>
        ) : (
          <div className="dashboard" data-stale={stale ? 'true' : undefined} aria-busy={stale ? 'true' : undefined}>
            <Headline summary={data} />
            <Highlights highlights={data.highlights} />
            <div className="viz-grid">
              <Aging aging={data.aging} />
              <Outcomes outcomes={data.outcomes} />
              <Causes causes={data.causes} />
              <Timing timing={data.timing} days={data.range.days} />
              <ResolveTimes outcomes={data.outcomes} />
            </div>
          </div>
        )}
      </main>
    </>
  )
}
