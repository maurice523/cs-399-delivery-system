import { useEffect, useRef } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { RANGES, carrierFromRows, describeFilter, filterToQuery, plural, queryToFilter } from '../cases/analytics.js'
import CaseTable from '../components/CaseTable.jsx'
import TopBar from '../components/TopBar.jsx'
import { updatedAt } from '../cases/format.js'
import { Banner, Empty } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

/** The cases behind a dashboard number (GET /api/analytics/cases?<filter>), as queue rows. */
export default function DashboardCases() {
  const [params] = useSearchParams()
  const filter = queryToFilter(params)
  const query = filterToQuery(filter)
  const { data: loaded, error, refresh } = usePolling(async () => ({ query, list: await api(`/api/analytics/cases?${query}`) }), 15000)
  const data = loaded?.list ?? null

  // Another drill-down loads at once instead of on the next tick.
  const shownQuery = useRef(query)
  useEffect(() => {
    if (shownQuery.current === query) return
    shownQuery.current = query
    refresh()
  }, [query, refresh])
  const rows = loaded?.query === query ? data.rows : null
  const words = describeFilter(filter, carrierFromRows(filter, rows))
  const title = params.get('label') || (words[0] ? words[0][0].toUpperCase() + words[0].slice(1) : 'Cases')
  const back = RANGES.includes(filter.days) ? `/dashboard?days=${filter.days}` : '/dashboard'

  return (
    <>
      <TopBar />
      <main className="page queue-page">
        <p className="back-link">
          <Link to={back}>← Dashboard</Link>
        </p>
        <div className="queue-head">
          <h1>{title}</h1>
          {data && <p className="muted queue-updated">Updated {updatedAt(data.generated_at)}</p>}
        </div>
        <p className="muted drill-filter">{words.length ? `Showing: ${words.join(' · ')}.` : 'Every case.'}</p>

        {error && <Banner>{data ? `${error} Showing the last data we got.` : error}</Banner>}

        {!rows ? (
          !error && <p className="page-note">Loading…</p>
        ) : rows.length === 0 ? (
          <Empty>No cases match.</Empty>
        ) : (
          <>
            <p className="muted queue-sort">
              {plural(data.count, 'case')}, newest detection first.
              {data.truncated && ` Showing the newest ${rows.length}.`}
            </p>
            <CaseTable rows={rows} nowMs={Date.parse(data.generated_at)} caption={`${title}: the cases behind this number.`} />
          </>
        )}
      </main>
    </>
  )
}
