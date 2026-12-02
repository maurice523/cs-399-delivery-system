import { Fragment, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import {
  caseStatusText,
  deadlineInfo,
  formatDuration,
  ownerText,
  parseView,
  scoreBand,
  segmentLabel,
  typeLabel,
  viewsFor,
} from '../cases/format.js'
import { FactorChips, SentimentDetail } from '../components/Factors.jsx'
import TopBar from '../components/TopBar.jsx'
import { Banner, Empty, StatusTag, formatWhen } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

const COLUMNS = 8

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

function CaseRow({ row, nowMs, openKey, onToggle }) {
  const navigate = useNavigate()
  const deadline = deadlineInfo(row, nowMs)
  const detailId = `case-${row.id}-why`
  const opened = openKey ? row.chips.find((f) => f.key === openKey) : null
  const where = [row.city, row.state].filter(Boolean).join(', ')

  // The case link is the real target; clicking elsewhere on the row is a mouse shortcut to it.
  function openCase(event) {
    if (event.target.closest('a, button')) return
    navigate(`/cases/${row.id}`)
  }

  return (
    <Fragment>
      <tr className="case-row" data-open={opened ? 'true' : undefined} onClick={openCase}>
        <td className="c-score" data-band={scoreBand(row.score)}>
          <span className="score">{row.score}</span>
          <span className="score-meter" aria-hidden="true">
            <span style={{ width: `${row.score}%` }} />
          </span>
        </td>
        <td className="c-case">
          <Link to={`/cases/${row.id}`} className="case-link">
            {typeLabel(row.type)}
          </Link>
          <span className="tracking muted">{row.tracking_number}</span>
        </td>
        <td className="c-customer">
          <span className="customer-name">{row.customer.name}</span>
          <span className="muted">
            {segmentLabel(row.customer.segment)}
            {where && ` · ${where}`}
          </span>
        </td>
        <td className="c-deadline" data-label="Deadline">
          {deadline.relative && (
            <span className="deadline" data-overdue={deadline.overdue ? 'true' : undefined}>
              {deadline.relative}
            </span>
          )}
          {row.promised_by && <span className="muted">{formatWhen(row.promised_by)}</span>}
        </td>
        <td className="c-owner" data-label="Owner">
          <span className={row.owner ? undefined : 'muted'}>{ownerText(row)}</span>
        </td>
        <td className="c-status" data-label="Status">
          <StatusTag status={`case-${row.status}`}>{caseStatusText(row)}</StatusTag>
        </td>
        <td className="c-age" data-label={row.status === 'resolved' ? 'Open for' : 'Age'}>
          {formatDuration(row.age_minutes)}
        </td>
        <td className="c-why">
          <FactorChips factors={row.chips} openKey={openKey} onToggle={onToggle} detailId={detailId} />
        </td>
      </tr>
      {opened && (
        <tr className="detail-row">
          <td colSpan={COLUMNS}>
            <SentimentDetail factor={opened} id={detailId} />
          </td>
        </tr>
      )}
    </Fragment>
  )
}

export default function Queue() {
  const { user } = useAuth()
  const [params] = useSearchParams()
  const view = parseView(params.get('view'), user.role)
  const views = viewsFor(user.role)
  const { data, error, refresh } = usePolling(() => api(`/api/exceptions?view=${view}`))
  const [open, setOpen] = useState(null) // { id, key }: the sentiment chip whose words are showing

  // A new tab loads at once instead of on the next 3-second tick.
  const shownView = useRef(view)
  useEffect(() => {
    if (shownView.current === view) return
    shownView.current = view
    setOpen(null)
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
          {data && (
            <p className="muted queue-updated">
              Updated {new Date(data.generated_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })}
            </p>
          )}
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
            <div className="queue-wrap">
              <table className="queue">
                <caption className="sr-only">
                  {current.label} cases. Each score out of 100 is explained by its top factors.
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Score</th>
                    <th scope="col">Case</th>
                    <th scope="col">Customer</th>
                    <th scope="col">Deadline</th>
                    <th scope="col">Owner</th>
                    <th scope="col">Status</th>
                    <th scope="col">{view === 'resolved_today' ? 'Open for' : 'Age'}</th>
                    <th scope="col">Why it ranks here</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <CaseRow
                      key={row.id}
                      row={row}
                      nowMs={nowMs}
                      openKey={open?.id === row.id ? open.key : null}
                      onToggle={(key) => setOpen((o) => (o?.id === row.id && o.key === key ? null : { id: row.id, key }))}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </main>
    </>
  )
}
