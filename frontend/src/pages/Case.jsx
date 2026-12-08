import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import {
  EMPTY_FORM,
  FIELD_IDS,
  FIELD_ORDER,
  actionBody,
  fitToPermissions,
  initialForm,
  isDirty,
  prefillForm,
  prefillGaps,
  savedMessage,
  setField,
  startAddressFix,
  validateForm,
  withDefaults,
} from '../cases/actionForm.js'
import { conflictFrom, editingVersion, hasNewerVersion, newestCase } from '../cases/conflict.js'
import { caseStatusText, deadlineInfo, formatStamp, ownerText, scoreBand, segmentLabel, typeLabel, updatedAt } from '../cases/format.js'
import { TYPE_LABELS } from '../cases/labels.js'
import { lastChangeBy } from '../cases/timeline.js'
import ActionForm from '../components/case/ActionForm.jsx'
import CustomerUpdate from '../components/case/CustomerUpdate.jsx'
import Timeline from '../components/case/Timeline.jsx'
import { FactorChips, SentimentDetail } from '../components/Factors.jsx'
import TopBar from '../components/TopBar.jsx'
import { Banner, STATUS_LABELS as ORDER_STATUS_LABELS, StatusTag, formatWhen } from '../components/ui.jsx'
import { OWNER_ROLES } from '../roles.js'
import { usePolling } from '../usePolling.js'

// Focus once React has rendered the element (a banner that just appeared, a heading). A timeout
// rather than requestAnimationFrame, which doesn't run in a background tab.
function focusLater(target) {
  setTimeout(() => (typeof target === 'string' ? document.getElementById(target) : target.current)?.focus(), 0)
}

function Header({ data, nowMs, canTake, onTake, canReopen, onReopen, busy }) {
  const deadline = deadlineInfo(data, nowMs)
  const route = data.route
  return (
    <header className="case-head">
      <div className="case-score" data-band={scoreBand(data.score)}>
        <span className="score">{data.score}</span>
        <span className="muted case-score-of">of 100</span>
      </div>
      <div className="case-title">
        <h1>
          {typeLabel(data.type)} <span className="tracking case-tracking">{data.tracking_number}</span>
        </h1>
        <p className="case-customer">
          <strong>{data.customer.name}</strong>
          <span className="muted">
            {' · '}
            {segmentLabel(data.customer.segment)}
            {data.customer.phone && ` · ${data.customer.phone}`}
          </span>
        </p>
      </div>
      <div className="case-head-actions">
        {canTake && (
          <button type="button" className="btn btn-primary" onClick={onTake} disabled={Boolean(busy)}>
            {busy === 'take' ? 'Taking…' : 'Take case'}
          </button>
        )}
        {canReopen && (
          <button type="button" className="btn btn-quiet" onClick={onReopen} disabled={Boolean(busy)}>
            Reopen…
          </button>
        )}
      </div>
      <dl className="case-facts">
        <div>
          <dt>Status</dt>
          <dd>
            <StatusTag status={`case-${data.status}`}>{caseStatusText(data)}</StatusTag>
          </dd>
        </div>
        <div>
          <dt>Owner</dt>
          <dd className={data.owner ? undefined : 'muted'}>{ownerText(data)}</dd>
        </div>
        <div>
          <dt>Deadline</dt>
          <dd>
            {deadline.relative && (
              <span className="deadline" data-overdue={deadline.overdue ? 'true' : undefined}>
                {deadline.relative}
              </span>
            )}
            {data.promised_by && <span className="muted"> {formatWhen(data.promised_by)}</span>}
          </dd>
        </div>
        <div>
          <dt>Route</dt>
          <dd>
            {route ? (
              <>
                {route.code} · {route.carrier}
                <span className="muted"> ({route.carrier_kind === 'contract' ? 'contract carrier' : 'company fleet'})</span>
              </>
            ) : (
              <span className="muted">No route · company fleet</span>
            )}
          </dd>
        </div>
        <div>
          <dt>Order</dt>
          <dd>
            {ORDER_STATUS_LABELS[data.order.status] ?? data.order.status}
            {data.order.delivered_at && <span className="muted"> · delivered {formatWhen(data.order.delivered_at)}</span>}
            {data.order.driver && <span className="muted"> · {data.order.driver.name}</span>}
          </dd>
        </div>
        <div>
          <dt>Address</dt>
          <dd>
            {data.order.address}, {data.order.city}
            {data.order.state && `, ${data.order.state}`}
          </dd>
        </div>
        <div>
          <dt>Package</dt>
          <dd>
            {data.order.package_description} <span className="muted">· {data.order.weight_kg} kg</span>
          </dd>
        </div>
        <div>
          <dt>Detected</dt>
          <dd>
            {formatStamp(data.detected_at)} <span className="muted">· {data.detected_by.replaceAll('_', ' ')}</span>
          </dd>
        </div>
        {data.order_dispatch && (
          <div className="case-fact-wide dispatch-note" data-status={data.order.status} data-dispatch={data.order_dispatch.state}>
            <dt>Dispatch</dt>
            <dd aria-live="polite">{data.order_dispatch.message}</dd>
          </div>
        )}
      </dl>
    </header>
  )
}

function WhyThisCase({ data, canAnalyze, onAnalyze, busy }) {
  const [openKey, setOpenKey] = useState(null)
  const shown = data.factors.filter((f) => f.points > 0 || f.status)
  const opened = openKey ? shown.find((f) => f.key === openKey) : null
  const unanalyzed = data.factors.some((f) => f.status === 'failed' || f.status === 'none')
  return (
    <section className="case-card" aria-labelledby="why-heading">
      <div className="card-head">
        <h2 id="why-heading">Why this case</h2>
        <span className="muted card-sub">
          {shown.map((f) => f.points).join(' + ') || '0'} = {data.score} of 100
        </span>
      </div>
      <FactorChips factors={shown} openKey={openKey} onToggle={(key) => setOpenKey((k) => (k === key ? null : key))} detailId="why-detail" />
      {opened && <SentimentDetail factor={opened} id="why-detail" />}
      {unanalyzed && (
        <div className="analyze-row">
          <p className="muted">
            {data.sentiment.enabled
              ? 'Some words on this case are not analyzed yet, so they count as 0.'
              : 'Sentiment analysis is turned off, so the words on this case count as 0.'}
          </p>
          {canAnalyze && (
            <button type="button" className="btn btn-quiet btn-small" onClick={onAnalyze} disabled={Boolean(busy)}>
              {busy === 'analyze' ? 'Analyzing…' : 'Analyze again'}
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function Recommendation({ rec, onPrefill, permissions, onDraftUpdate }) {
  // Only offer to fill in what this viewer can log: a note from customer service saying
  // "Replacement requested" would claim an action nobody took.
  const usable = (prefill) => Boolean(prefill) && permissions.action_types.includes(prefill.action_type)
  const canFill = usable(rec.prefill)
  const fillAlt = rec.alternatives.some((alt) => usable(alt.prefill))
  return (
    <section className="case-card rec-card" aria-labelledby="rec-heading">
      <h2 id="rec-heading">Recommended next action</h2>
      <p className="rec-action">{rec.action}</p>
      <p className="muted rec-why">{rec.why}</p>
      {rec.customer_update && (
        <div className="rec-update">
          <p>This step includes an update to the customer.</p>
          {permissions.can_send_update && (
            <button type="button" className="btn btn-quiet btn-small" onClick={onDraftUpdate}>
              Draft the update
            </button>
          )}
        </div>
      )}
      <p className="muted rec-rule">
        Rule: <code>{rec.rule}</code>
      </p>
      {canFill && (
        <button type="button" className="btn btn-quiet" onClick={() => onPrefill(rec.prefill, rec.action)}>
          Fill in the form
        </button>
      )}
      {rec.alternatives.length > 0 && (
        <div className="rec-alts">
          <h3>Or instead</h3>
          <ul>
            {rec.alternatives.map((alt) => (
              <li key={alt.action}>
                <span>{alt.action}</span>
                {usable(alt.prefill) && (
                  <button type="button" className="btn btn-quiet btn-small" onClick={() => onPrefill(alt.prefill, alt.action)}>
                    Fill in
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(canFill || fillAlt) && <p className="muted form-hint">Filling in sends nothing. Check the form, then submit it.</p>}
    </section>
  )
}

function OwnerAndType({ data, staff, busy, onAssign, onChangeType }) {
  const [ownerId, setOwnerId] = useState('')
  const [newType, setNewType] = useState('')
  const [typeNote, setTypeNote] = useState('')
  const perms = data.permissions
  if (!perms.can_assign && !perms.can_change_type) return null
  const candidates = (staff ?? []).filter((s) => s.id !== data.owner?.id)

  return (
    <section className="case-card" aria-labelledby="owner-heading">
      <h2 id="owner-heading">Owner and type</h2>
      {perms.can_assign && (
        <form
          className="inline-form"
          onSubmit={async (e) => {
            e.preventDefault()
            if (!ownerId) return
            if (await onAssign(Number(ownerId))) setOwnerId('')
          }}
        >
          <label htmlFor="owner-picker">{data.owner ? 'Hand on to' : 'Assign to'}</label>
          <div className="inline-row">
            <select id="owner-picker" value={ownerId} onChange={(e) => setOwnerId(e.target.value)} disabled={!staff}>
              <option value="">{staff ? 'Choose a person…' : 'Loading…'}</option>
              {candidates.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.role === 'manager' ? 'manager' : 'dispatcher'}, {s.open_cases} open)
                </option>
              ))}
            </select>
            <button type="submit" className="btn btn-quiet" disabled={!ownerId || Boolean(busy)}>
              {busy === 'assign' ? 'Assigning…' : 'Assign'}
            </button>
          </div>
        </form>
      )}
      {perms.can_change_type && (
        <form
          className="inline-form"
          onSubmit={async (e) => {
            e.preventDefault()
            if (!newType) return
            if (await onChangeType(newType, typeNote)) {
              setNewType('')
              setTypeNote('')
            }
          }}
        >
          <label htmlFor="type-picker">Change type</label>
          <div className="inline-row">
            <select id="type-picker" value={newType} onChange={(e) => setNewType(e.target.value)}>
              <option value="">Keep {typeLabel(data.type).toLowerCase()}</option>
              {Object.entries(TYPE_LABELS)
                .filter(([key]) => key !== data.type)
                .map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
            </select>
            <button type="submit" className="btn btn-quiet" disabled={!newType || Boolean(busy)}>
              {busy === 'type' ? 'Changing…' : 'Change'}
            </button>
          </div>
          {newType && (
            <>
              <label htmlFor="type-note" className="sub-label">
                Why <span className="muted">(optional)</span>
              </label>
              <input id="type-note" value={typeNote} maxLength={500} onChange={(e) => setTypeNote(e.target.value)} />
            </>
          )}
        </form>
      )}
    </section>
  )
}

function OtherCases({ cases }) {
  if (!cases.length) return null
  return (
    <section className="case-card" aria-labelledby="other-heading">
      <h2 id="other-heading">Other cases on this order</h2>
      <ul className="other-cases">
        {cases.map((c) => (
          <li key={c.id}>
            <Link to={`/cases/${c.id}`}>
              {typeLabel(c.type)}, detected {formatWhen(c.detected_at)}
            </Link>{' '}
            <StatusTag status={`case-${c.status}`}>{caseStatusText(c)}</StatusTag>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function Case() {
  const { id } = useParams()
  const caseId = Number(id)
  const { user, expire } = useAuth()
  const path = `/api/exceptions/${caseId}`
  const { data: polled, error: pollError } = usePolling(() => api(path))
  const [written, setWritten] = useState(null) // the reply to this person's latest write or reload
  const data = newestCase(polled?.id === caseId ? polled : null, written?.id === caseId ? written : null)

  const [form, setForm] = useState(EMPTY_FORM)
  const [errors, setErrors] = useState({})
  const [baseVersion, setBaseVersion] = useState(null) // the version the typed input started from
  const [conflict, setConflict] = useState(null)
  const [notice, setNotice] = useState(null) // { kind, text }
  const [busy, setBusy] = useState(null)
  const [staff, setStaff] = useState(null)

  const noticeRef = useRef(null)
  const conflictRef = useRef(null)
  const formHeadingRef = useRef(null)
  const updateRef = useRef(null)

  const [cities, setCities] = useState(null) // served cities, for a corrected address; null until loaded

  const canOwn = OWNER_ROLES.includes(user.role)
  useEffect(() => {
    if (!canOwn) return
    api('/api/staff?can_own=true')
      .then(setStaff)
      .catch(() => setStaff([]))
    // Without the list the city is a text box and the backend checks it.
    api('/api/cities')
      .then(setCities)
      .catch(() => setCities(null))
  }, [canOwn])

  // Another case: start over.
  const [shownId, setShownId] = useState(caseId)
  if (shownId !== caseId) {
    setShownId(caseId)
    setForm(EMPTY_FORM)
    setErrors({})
    setBaseVersion(null)
    setConflict(null)
    setNotice(null)
  }

  const perms = data?.permissions
  const filled = perms ? withDefaults(form, perms) : form
  const dirty = perms ? isDirty(filled, initialForm(perms)) : false
  const latestVersion = data?.version ?? null
  const versions = { dirty, baseVersion, latestVersion }
  const newer = hasNewerVersion(versions) && !conflict

  const handleError = useCallback(
    (error) => {
      const found = conflictFrom(error)
      if (found) {
        setConflict(found)
        focusLater(conflictRef)
      } else if (error.status === 401) {
        expire()
      } else {
        setNotice({ kind: 'error', text: error.message })
        focusLater(noticeRef)
      }
    },
    [expire],
  )

  // Send one write. Every write returns the whole case page, which replaces what is shown.
  // `message` is the success line, or a function of the reply that returns it.
  async function write(kind, url, body, message) {
    setBusy(kind)
    setNotice(null)
    setConflict(null)
    try {
      const fresh = await api(url, { method: 'POST', body })
      setWritten(fresh)
      setNotice({ kind: 'ok', text: typeof message === 'function' ? message(fresh) : message })
      focusLater(noticeRef)
      return fresh
    } catch (error) {
      handleError(error)
      return null
    } finally {
      setBusy(null)
    }
  }

  // Writes other than the action form go from the version on screen. If the person also has
  // unsaved input that started from that same version, it moves along with them.
  async function sideWrite(kind, url, body, message) {
    const sent = data.version
    const fresh = await write(kind, url, { ...body, version: sent }, message)
    if (fresh && dirty && baseVersion === sent) setBaseVersion(fresh.version)
    return Boolean(fresh)
  }

  function edit(next) {
    if (!dirty) setBaseVersion(data.version)
    setForm(next)
    if (notice?.kind === 'ok') setNotice(null)
  }

  function onChange(name, value) {
    edit(name === 'fix_address' && value ? startAddressFix(filled, data.order) : setField(filled, name, value))
    if (errors[name]) setErrors((e) => ({ ...e, [name]: undefined }))
  }

  function onPrefill(prefill, action) {
    edit(prefillForm(prefill, perms))
    setErrors({})
    const gaps = prefillGaps(prefill, perms, data.status)
    setNotice(
      gaps.length
        ? { kind: 'info', text: `Filled in "${action}". You can't ${gaps.join(' or ')} on this case, so that part was left out.` }
        : null,
    )
    focusLater(FIELD_IDS.note)
  }

  function onReopen() {
    edit({ ...EMPTY_FORM, action_type: 'note', status: 'in_progress' })
    focusLater(FIELD_IDS.note)
  }

  function clearForm() {
    setForm(EMPTY_FORM)
    setErrors({})
    setBaseVersion(null)
    setConflict(null)
  }

  async function submitAction(event) {
    event.preventDefault()
    const found = validateForm(filled, perms, cities)
    setErrors(found)
    const first = FIELD_ORDER.find((name) => found[name])
    if (first) {
      document.getElementById(FIELD_IDS[first])?.focus()
      return
    }
    const body = actionBody(filled, editingVersion(versions))
    // Scheduling the redelivery of a held order sends it back to dispatch: say where it went.
    const requeues = body.action_type === 'scheduled_redelivery' && data.order.status === 'under-review'
    const fresh = await write('action', `${path}/actions`, body, (reply) =>
      savedMessage(
        body,
        requeues && reply.order.status !== 'under-review' ? reply.order_dispatch : null,
        body.address ? { ...reply.order, route: reply.route?.code ?? null } : null,
      ),
    )
    if (fresh) {
      setForm(EMPTY_FORM)
      setBaseVersion(null)
    }
  }

  // The customer update card's writes and reloads. A sent update bumps the version like a side
  // write, so unsaved action-form input that started from the same version moves along with it.
  function onUpdateCase(fresh, sentVersion) {
    setWritten(fresh)
    if (dirty && baseVersion === sentVersion) setBaseVersion(fresh.version)
  }

  async function reloadCase() {
    const fresh = await api(path)
    setWritten(fresh)
    return fresh
  }

  // Reload after a conflict or a newer version: show the latest case and let the typed input be
  // sent against it. The input stays in the form.
  async function reload() {
    setBusy('reload')
    try {
      const fresh = await api(path)
      setWritten(fresh)
      setConflict(null)
      setBaseVersion(fresh.version)
      if (dirty) {
        const fitted = fitToPermissions(filled, fresh.permissions)
        setForm(fitted.form)
        const lost = fitted.dropped.length ? ` ${fitted.dropped.join(' and ')} no longer applied, so ${fitted.dropped.length > 1 ? 'they were' : 'it was'} cleared.` : ''
        setNotice({ kind: 'info', text: `Reloaded version ${fresh.version}. Your input is still in the form.${lost} Check it against the changes, then submit.` })
      } else setNotice(null)
      focusLater(formHeadingRef)
    } catch (error) {
      handleError(error)
    } finally {
      setBusy(null)
    }
  }

  if (!data) {
    return (
      <>
        <TopBar />
        <main className="page case-page">
          <p className="back-link">
            <Link to="/queue">← Queue</Link>
          </p>
          {pollError ? <Banner>{pollError}</Banner> : <p className="page-note">Loading…</p>}
        </main>
      </>
    )
  }

  const nowMs = Date.parse(data.generated_at)
  const canSubmit = perms.action_types.length > 0

  return (
    <>
      <TopBar />
      <main className="page case-page">
        <div className="case-topline">
          <p className="back-link">
            <Link to="/queue">← Queue</Link>
          </p>
          <p className="muted queue-updated">
            Version {data.version} · updated {updatedAt(data.generated_at)}
          </p>
        </div>

        {pollError && <Banner>{`${pollError} Showing the last data we got.`}</Banner>}

        {conflict && (
          <Banner kind="warn" ref={conflictRef} focusable>
            <div className="banner-row">
              <span>
                <strong>Not saved.</strong> {conflict.message} Your input is kept.
              </span>
              <button type="button" className="btn btn-quiet btn-small" onClick={reload} disabled={busy === 'reload'}>
                {busy === 'reload' ? 'Reloading…' : 'Reload'}
              </button>
            </div>
          </Banner>
        )}

        {newer && (
          <Banner kind="info">
            <div className="banner-row">
              <span>
                {lastChangeBy(data.timeline) ?? 'Someone'} changed this case while you were typing (version {baseVersion} → {data.version}).
                Your input is kept. Reload to send it against the latest version.
              </span>
              <button type="button" className="btn btn-quiet btn-small" onClick={reload} disabled={busy === 'reload'}>
                {busy === 'reload' ? 'Reloading…' : 'Reload'}
              </button>
            </div>
          </Banner>
        )}

        <Header
          data={data}
          nowMs={nowMs}
          canTake={perms.can_take}
          onTake={() => sideWrite('take', `${path}/assign`, { owner_id: user.id }, 'You own this case now.')}
          canReopen={perms.can_reopen}
          onReopen={onReopen}
          busy={busy}
        />

        <div className="notice-slot" ref={noticeRef} tabIndex={-1}>
          {notice && <Banner kind={notice.kind}>{notice.text}</Banner>}
        </div>

        <div className="case-grid">
          <div className="case-main">
            <WhyThisCase
              data={data}
              canAnalyze={perms.can_analyze}
              onAnalyze={() => write('analyze', `${path}/analyze`, undefined, 'Analysis finished. The score above is up to date.')}
              busy={busy}
            />
            <Timeline entries={data.timeline} sentimentEnabled={data.sentiment.enabled} />
            <OtherCases cases={data.other_cases} />
          </div>
          <div className="case-side">
            <Recommendation
              rec={data.recommendation}
              onPrefill={onPrefill}
              permissions={perms}
              onDraftUpdate={() => updateRef.current?.start()}
            />
            {canSubmit && (
              <ActionForm
                form={filled}
                errors={errors}
                permissions={perms}
                caseStatus={data.status}
                dirty={dirty}
                busy={busy === 'action'}
                onChange={onChange}
                onSubmit={submitAction}
                onClear={clearForm}
                headingRef={formHeadingRef}
                cities={cities}
              />
            )}
            {perms.can_send_update && (
              <CustomerUpdate key={data.id} ref={updateRef} data={data} onCase={onUpdateCase} reloadCase={reloadCase} />
            )}
            <OwnerAndType
              data={data}
              staff={staff}
              busy={busy}
              onAssign={(ownerId) => {
                const name = staff?.find((s) => s.id === ownerId)?.name ?? 'them'
                return sideWrite('assign', `${path}/assign`, { owner_id: ownerId }, `Assigned to ${name}.`)
              }}
              onChangeType={(type, note) =>
                sideWrite('type', `${path}/type`, { type, note: note.trim() || null }, `Type changed to ${typeLabel(type).toLowerCase()}.`)
              }
            />
          </div>
        </div>
      </main>
    </>
  )
}
