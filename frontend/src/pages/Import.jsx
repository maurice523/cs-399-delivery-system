import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, apiUrl } from '../api.js'
import { useAuth } from '../auth.jsx'
import { formatStamp, typeLabel } from '../cases/format.js'
import {
  IMPORT_COLUMNS,
  MAX_IMPORT_BYTES,
  MAX_IMPORT_ROWS,
  batchErrorsNote,
  caseChangeText,
  checkFile,
  errorsHint,
  errorCodeLabel,
  formatBytes,
  importSentimentText,
  linesText,
  parseBatchId,
  plural,
  reportCounts,
  reportHeadline,
} from '../cases/imports.js'
import { CASE_STATUS_LABELS } from '../cases/labels.js'
import TopBar from '../components/TopBar.jsx'
import { Banner, Empty, StatusTag } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

const HISTORY_LIMIT = 20
const TONE_LABELS = { analyzed: 'Analyzed', failed: 'Analysis failed', none: 'Not analyzed' }

function focusLater(ref) {
  setTimeout(() => ref.current?.focus(), 0)
}

function ErrorTable({ errors, caption }) {
  return (
    <div className="viz-table-wrap">
      <table className="viz-table import-errors">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" className="num">
              Line
            </th>
            <th scope="col">Tracking number</th>
            <th scope="col">Problem</th>
            <th scope="col">Details</th>
          </tr>
        </thead>
        <tbody>
          {errors.map((e) => (
            <tr key={`${e.line}-${e.code}`}>
              <td className="num">{e.line}</td>
              <td className="tracking">{e.tracking_number ?? <span className="muted">none</span>}</td>
              <td>
                <span className="import-code" title={e.code}>
                  {errorCodeLabel(e.code)}
                </span>
              </td>
              <td>{e.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Report({ report, headingRef }) {
  const sentiment = importSentimentText(report.sentiment, report.tickets_added)
  return (
    <section className="case-card import-report" aria-labelledby="report-heading">
      <div className="card-head">
        <h2 id="report-heading" ref={headingRef} tabIndex={-1}>
          Imported {report.batch.filename}
        </h2>
        <span className="muted card-sub">Import #{report.batch.id}</span>
      </div>
      <p className="import-headline">{reportHeadline(report)}</p>
      <dl className="import-counts">
        {reportCounts(report).map((c) => (
          <div key={c.key} data-key={c.key} data-zero={c.value === 0 ? 'true' : undefined}>
            <dt>{c.label}</dt>
            <dd>{c.value}</dd>
          </div>
        ))}
      </dl>
      {sentiment && <p className="muted import-sentiment">{sentiment}</p>}

      {report.cases.length > 0 && (
        <div className="import-block">
          <h3>Cases this file touched</h3>
          <ul className="import-cases">
            {report.cases.map((c) => (
              <li key={c.exception_id}>
                <Link to={`/cases/${c.exception_id}`} className="case-link">
                  {c.type_label} · <span className="tracking">{c.tracking_number}</span>
                </Link>
                <StatusTag status={`case-${c.status}`}>{CASE_STATUS_LABELS[c.status] ?? c.status}</StatusTag>
                <span className="muted">
                  {caseChangeText(c)} · {linesText(c.lines)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {report.errors.length > 0 && (
        <div className="import-block">
          <h3>
            Rows turned down <span className="count">{report.errors.length}</span>
          </h3>
          <p className="muted form-hint">{errorsHint(report.errors)}</p>
          <ErrorTable errors={report.errors} caption={`Rows of ${report.batch.filename} that were turned down`} />
        </div>
      )}
    </section>
  )
}

function UploadCard({ onImported }) {
  const { expire } = useAuth()
  const [file, setFile] = useState(null)
  const [problem, setProblem] = useState(null) // the file can't go: { text, fromServer }
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef(null)
  const problemRef = useRef(null)

  function choose(chosen) {
    setFile(chosen ?? null)
    setProblem(null)
  }

  async function upload(event) {
    event.preventDefault()
    const found = checkFile(file)
    if (found) {
      setProblem({ text: found, fromServer: false })
      focusLater(problemRef)
      return
    }
    setBusy(true)
    setProblem(null)
    try {
      const form = new FormData()
      form.append('file', file, file.name)
      const report = await api('/api/import/events', { method: 'POST', body: form })
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
      onImported(report)
    } catch (error) {
      if (error.status === 401) expire()
      else {
        setProblem({ text: error.message, fromServer: [413, 415, 422].includes(error.status) })
        focusLater(problemRef)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="case-card import-upload" aria-labelledby="upload-heading">
      <h2 id="upload-heading">Upload a file</h2>
      <form onSubmit={upload} noValidate>
        <label
          className="drop-zone"
          data-dragging={dragging ? 'true' : undefined}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            choose(e.dataTransfer.files?.[0])
          }}
        >
          <span className="drop-title">{file ? file.name : 'Drop a CSV file here, or choose one'}</span>
          <span className="muted drop-sub">
            {file ? formatBytes(file.size) : `One file at a time, up to ${formatBytes(MAX_IMPORT_BYTES)} and ${MAX_IMPORT_ROWS} rows.`}
          </span>
          <input
            ref={inputRef}
            id="import-file"
            type="file"
            accept=".csv,text/csv"
            className="drop-input"
            onChange={(e) => choose(e.target.files?.[0])}
            aria-describedby={problem ? 'import-problem' : undefined}
          />
        </label>

        <div className="notice-slot" ref={problemRef} tabIndex={-1} id="import-problem">
          {problem && (
            <Banner kind="error">
              {problem.fromServer ? (
                <>
                  <strong>Nothing was imported.</strong> {problem.text}
                  {/[^.!?]$/.test(problem.text) ? '.' : ''} Fix the file and upload it again.
                </>
              ) : (
                problem.text
              )}
            </Banner>
          )}
        </div>

        <div className="form-actions import-actions">
          <button type="submit" className="btn btn-primary" disabled={!file || busy}>
            {busy ? 'Importing…' : 'Import'}
          </button>
          {file && !busy && (
            <button
              type="button"
              className="btn btn-quiet"
              onClick={() => {
                choose(null)
                if (inputRef.current) inputRef.current.value = ''
              }}
            >
              Clear
            </button>
          )}
          {busy && <span className="muted form-hint">Checking each row and scoring the tickets. This can take a few seconds.</span>}
        </div>
      </form>

      <p className="import-samples">
        Download a sample:{' '}
        <a href={apiUrl('/api/import/samples/good')} download="routewise-sample-good.csv">
          a good file
        </a>{' '}
        (opens and updates cases on the demo data) or{' '}
        <a href={apiUrl('/api/import/samples/broken')} download="routewise-sample-broken.csv">
          a broken one
        </a>{' '}
        (one error of each kind). Their times are counted back from now.
      </p>

      <details className="import-columns">
        <summary>What the file needs</summary>
        <p className="muted">
          A header row naming these six columns, in any order (other columns are ignored). Each row is checked on its own: good rows
          go through the same rules as live events, and bad ones come back with their line and the reason.
        </p>
        <dl>
          {IMPORT_COLUMNS.map((c) => (
            <div key={c.name}>
              <dt>
                <code>{c.name}</code>
              </dt>
              <dd>{c.what}</dd>
            </div>
          ))}
        </dl>
        <pre className="import-example">
          {`tracking_number,source,event_type,occurred_at,note,ticket_category
TRK-TUXK3S,carrier_portal,damaged,2026-12-02T04:22:00Z,Two cartons crushed,
TRK-R6QKJB,cs_ticket,customer_complaint,2026-12-02T05:37:00Z,"Nobody told us about a delay.",delay`}
        </pre>
      </details>
    </section>
  )
}

function History({ data, error, selectedId }) {
  return (
    <section className="case-card" aria-labelledby="history-heading">
      <div className="card-head">
        <h2 id="history-heading">Import history</h2>
        {data && (
          <span className="muted card-sub">
            {data.total > data.batches.length ? `The newest ${data.batches.length} of ${data.total}` : plural(data.total, 'import')}
          </span>
        )}
      </div>
      {error && <Banner>{data ? `${error} Showing the last data we got.` : error}</Banner>}
      {!data ? (
        !error && <p className="muted">Loading…</p>
      ) : data.batches.length === 0 ? (
        <Empty>No files imported yet.</Empty>
      ) : (
        <div className="viz-table-wrap">
          <table className="viz-table import-history">
            <caption className="sr-only">Past imports, newest first</caption>
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col">When</th>
                <th scope="col">By</th>
                <th scope="col" className="num">
                  Saved
                </th>
                <th scope="col" className="num">
                  Turned down
                </th>
                <th scope="col" className="num">
                  Events
                </th>
                <th scope="col" className="num">
                  Tickets
                </th>
              </tr>
            </thead>
            <tbody>
              {data.batches.map((b) => (
                <tr key={b.id} aria-current={b.id === selectedId ? 'true' : undefined}>
                  <th scope="row">
                    <Link to={`?batch=${b.id}`} className="import-file-link">
                      {b.filename}
                    </Link>
                  </th>
                  <td className="nowrap">{formatStamp(b.created_at)}</td>
                  <td>{b.staff.name}</td>
                  <td className="num">{b.rows_ok}</td>
                  <td className="num" data-bad={b.rows_failed ? 'true' : undefined}>
                    {b.rows_failed}
                  </td>
                  <td className="num">{b.events}</td>
                  <td className="num">{b.tickets}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function BatchDetail({ id, headingRef }) {
  const { expire } = useAuth()
  const [state, setState] = useState({ id: null, batch: null, error: null })

  useEffect(() => {
    let live = true
    api(`/api/import/batches/${id}`)
      .then((batch) => live && setState({ id, batch, error: null }))
      .catch((error) => {
        if (!live) return
        if (error.status === 401) expire()
        else setState({ id, batch: null, error: error.status === 404 ? `There is no import #${id}.` : error.message })
      })
    return () => {
      live = false
    }
  }, [id, expire])

  const loaded = state.id === id
  const batch = loaded ? state.batch : null
  const note = batch ? batchErrorsNote(batch) : null

  return (
    <section className="case-card import-detail" aria-labelledby="detail-heading">
      <div className="card-head">
        <h2 id="detail-heading" ref={headingRef} tabIndex={-1}>
          {batch ? batch.filename : `Import #${id}`}
        </h2>
        <Link to="/import" className="btn btn-quiet btn-small">
          Close
        </Link>
      </div>
      {!loaded ? (
        <p className="muted">Loading…</p>
      ) : state.error ? (
        <Banner>{state.error}</Banner>
      ) : (
        <>
          <p className="muted">
            Import #{batch.id} · {formatStamp(batch.created_at)} by {batch.staff.name} · {plural(batch.rows_ok, 'row')} saved,{' '}
            {batch.rows_failed} turned down
          </p>

          <div className="import-block">
            <h3>
              Rows turned down {batch.errors && <span className="count">{batch.errors.length}</span>}
            </h3>
            {note ? <p className="muted">{note}</p> : <ErrorTable errors={batch.errors} caption={`Rows of ${batch.filename} that were turned down`} />}
          </div>

          <div className="import-block">
            <h3>
              Carrier events <span className="count">{batch.imported_events.length}</span>
            </h3>
            {batch.imported_events.length === 0 ? (
              <p className="muted">None in this file.</p>
            ) : (
              <div className="viz-table-wrap">
                <table className="viz-table">
                  <caption className="sr-only">Carrier events from {batch.filename}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Tracking number</th>
                      <th scope="col">Event</th>
                      <th scope="col">When</th>
                      <th scope="col">Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {batch.imported_events.map((e) => (
                      <tr key={e.id}>
                        <td className="tracking">{e.tracking_number}</td>
                        <td>{e.label}</td>
                        <td className="nowrap">{formatStamp(e.occurred_at)}</td>
                        <td>{e.note ?? <span className="muted">–</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="import-block">
            <h3>
              Customer tickets <span className="count">{batch.imported_tickets.length}</span>
            </h3>
            {batch.imported_tickets.length === 0 ? (
              <p className="muted">None in this file.</p>
            ) : (
              <div className="viz-table-wrap">
                <table className="viz-table">
                  <caption className="sr-only">Customer tickets from {batch.filename}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Case</th>
                      <th scope="col">Category</th>
                      <th scope="col">When</th>
                      <th scope="col">Customer&apos;s words</th>
                      <th scope="col">Tone</th>
                    </tr>
                  </thead>
                  <tbody>
                    {batch.imported_tickets.map((t) => (
                      <tr key={t.id}>
                        <td>
                          <Link to={`/cases/${t.exception_id}`} className="tracking">
                            {t.tracking_number}
                          </Link>
                        </td>
                        <td>{typeLabel(t.category)}</td>
                        <td className="nowrap">{formatStamp(t.created_at)}</td>
                        <td>{t.customer_text}</td>
                        <td className={t.sentiment_status === 'analyzed' ? undefined : 'muted'}>{TONE_LABELS[t.sentiment_status] ?? t.sentiment_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  )
}

/** The manager imports carrier portal events and customer-service tickets from a CSV file (FR-1). */
export default function Import() {
  const [params] = useSearchParams()
  const selectedId = parseBatchId(params.get('batch'))
  const { data: history, error: historyError, refresh } = usePolling(() => api(`/api/import/batches?limit=${HISTORY_LIMIT}`), 15000)
  const [report, setReport] = useState(null)
  const reportRef = useRef(null)
  const detailRef = useRef(null)

  // Opening an import from the history moves focus to it.
  const shownId = useRef(selectedId)
  useEffect(() => {
    if (shownId.current === selectedId) return
    shownId.current = selectedId
    if (selectedId) focusLater(detailRef)
  }, [selectedId])

  return (
    <>
      <TopBar />
      <main className="page import-page">
        <h1>Import carrier events and tickets</h1>
        <p className="muted page-lede">
          Upload a CSV file from a contract carrier&apos;s portal or the customer-service inbox. Saved rows open cases or join an
          order&apos;s open case, the same way live events do.
        </p>

        <UploadCard
          onImported={(fresh) => {
            setReport(fresh)
            refresh()
            focusLater(reportRef)
          }}
        />
        {report && <Report report={report} headingRef={reportRef} />}
        <History data={history} error={historyError} selectedId={selectedId} />
        {selectedId && <BatchDetail key={selectedId} id={selectedId} headingRef={detailRef} />}
      </main>
    </>
  )
}
