import { useEffect, useRef } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { parseView, updatedAt, viewsFor } from '../cases/format.js'
import CaseTable from '../components/CaseTable.jsx'
import TopBar from '../components/TopBar.jsx'
import { Banner, Empty } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

function ViewTabs({ views, current, counts }) {
  return (
    <nav className="views" aria-label="Queue views">
      <ul>
        {views.map((v) => (
          <li key={v.key}>
            <Link to={`?view=${v.key}`} className="view-tab" aria-current={v.key === current ? 'page' : undefined}>
              {v.label}{' '}
              <span className="view-count">{counts ? counts[v.key] : '–'}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}

export default function Queue() {
  const { user } = useAuth()
  const [params] = useSearchParams()
  const view = parseView(params.get('view'), user.role)
  const views = viewsFor(user.role)
  const { data, error, refresh } = usePolling(() => api(`/api/exceptions?view=${view}`))

  // A new tab loads at once instead of on the next 3-second tick.
  const shownView = useRef(view)
  useEffect(() => {
    if (shownView.current === view) return
    shownView.current = view
    refresh()
  }, [view, refresh])

  const current = views.find((v) => v.key === view)
  const rows = data && data.view === view ? data.rows : null
  const nowMs = data ? Date.parse(data.generated_at) : 0 // only used once rows have loaded

  return (
    <>
      <TopBar />
      <main className="page queue-page">
        <div className="queue-head">
          <h1>Exception queue</h1>
          {data && <p className="muted queue-updated">Updated {updatedAt(data.generated_at)}</p>}
        </div>

        {error && <Banner>{data ? `${error} Showing the last data we got.` : error}</Banner>}

        <ViewTabs views={views} current={view} counts={data?.counts} />

        {!rows ? (
          !error && <p className="page-note">Loading…</p>
        ) : rows.length === 0 ? (
          <Empty>{current.empty}</Empty>
        ) : (
          <>
            <p className="muted queue-sort">
              {rows.length} {rows.length === 1 ? 'case' : 'cases'},{' '}
              {view === 'resolved_today' ? 'most recently resolved first.' : 'highest score first.'}
            </p>
            <CaseTable
              key={view}
              rows={rows}
              nowMs={nowMs}
              caption={`${current.label} cases. Each score out of 100 is explained by its top factors.`}
              ageHeader={view === 'resolved_today' ? 'Open for' : 'Age'}
            />
          </>
        )}
      </main>
    </>
  )
}
