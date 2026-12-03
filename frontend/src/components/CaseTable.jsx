import { Fragment, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ageHeaderFor, caseStatusText, deadlineInfo, formatDuration, ownerText, scoreBand, segmentLabel, typeLabel } from '../cases/format.js'
import { FactorChips, SentimentDetail } from './Factors.jsx'
import { StatusTag, formatWhen } from './ui.jsx'

const COLUMNS = 9

function CaseRow({ row, nowMs, openKey, onToggle }) {
  const navigate = useNavigate()
  const deadline = deadlineInfo(row, nowMs)
  const detailId = `case-${row.id}-why`
  const opened = openKey ? row.chips.find((f) => f.key === openKey) : null
  const where = [row.city, row.state].filter(Boolean).join(', ')
  const resolved = row.status === 'resolved'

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
        <td className="c-next" data-label="Next step">
          {row.next_action && !resolved ? (
            <span className="next-action" title={`Rule: ${row.next_action.rule}`}>
              {row.next_action.action}
            </span>
          ) : (
            <span className="muted">–</span>
          )}
        </td>
        <td className="c-age" data-label={resolved ? 'Open for' : 'Age'}>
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

/**
 * Cases as queue rows (QueueRowOut): the queue's tabs and the dashboard's drill-down both use it.
 * `nowMs` is the server's generated_at, so deadlines agree with the scores. The age column says
 * "Open for" as soon as a resolved row is in it, unless `ageHeader` names it.
 */
export default function CaseTable({ rows, nowMs, caption, ageHeader = ageHeaderFor(rows) }) {
  const [open, setOpen] = useState(null) // { id, key }: the sentiment chip whose words are showing
  return (
    <div className="queue-wrap">
      <table className="queue">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Score</th>
            <th scope="col">Case</th>
            <th scope="col">Customer</th>
            <th scope="col">Deadline</th>
            <th scope="col">Owner</th>
            <th scope="col">Status</th>
            <th scope="col">Next step</th>
            <th scope="col">{ageHeader}</th>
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
  )
}
