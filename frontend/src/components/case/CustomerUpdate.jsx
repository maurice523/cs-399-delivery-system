import { useEffect, useImperativeHandle, useRef, useState } from 'react'
import { api } from '../../api.js'
import { useAuth } from '../../auth.jsx'
import { conflictFrom } from '../../cases/conflict.js'
import { lastChangeBy } from '../../cases/timeline.js'
import { changedBy, isEdited, isStaleDraft, templateText, updateBody, validateUpdate } from '../../cases/update.js'
import { Banner } from '../ui.jsx'

const FIELD_ID = 'update-body'


/**
 * The "Customer update" card: get a draft from the case's template, edit it, and log it as sent.
 * Simulated: nothing is emailed or texted. A draft belongs to the case version it was built from;
 * if the case changes first, the send is refused (409) and the person gets a new draft or keeps
 * their text against the latest version, as on the action form.
 *
 * `onCase(fresh, sentVersion)` hands the case page the reply to a send or reload.
 * `ref.start()` gets a draft (the recommendation's "Draft the update" button).
 */
export default function CustomerUpdate({ data, onCase, reloadCase, ref }) {
  const { user, expire } = useAuth()
  const path = `/api/exceptions/${data.id}`
  const [draft, setDraft] = useState(null) // { body, version, template_key, max_length }
  const [text, setText] = useState('')
  const [error, setError] = useState(null) // the field's own problem
  const [conflict, setConflict] = useState(null)
  const [notice, setNotice] = useState(null) // { kind, text }
  const [busy, setBusy] = useState(null)
  const noticeRef = useRef(null)
  const headingRef = useRef(null)
  const fieldRef = useRef(null)

  // Focus moves once React has rendered the target: the text box may only appear with the draft.
  const focusTarget = useRef(null) // 'field' | 'notice'
  useEffect(() => {
    if (!focusTarget.current) return
    const target = focusTarget.current === 'field' ? fieldRef.current : noticeRef.current
    if (!target) return
    focusTarget.current = null
    target.focus()
  })
  const focusLater = (which) => {
    focusTarget.current = which
  }

  const stale = isStaleDraft(draft, data.version) && !conflict
  const edited = isEdited(draft, text)

  function fail(failure) {
    if (failure.status === 401) {
      expire()
      return
    }
    const found = conflictFrom(failure)
    if (found) setConflict(found)
    else setNotice({ kind: 'error', text: failure.message })
    focusLater('notice')
  }

  async function getDraft() {
    setBusy('draft')
    setNotice(null)
    setConflict(null)
    setError(null)
    try {
      const fresh = await api(`${path}/draft`)
      setDraft(fresh)
      setText(fresh.body)
      if (draft) setNotice({ kind: 'info', text: `New draft from version ${fresh.version}.` })
      focusLater('field')
    } catch (failure) {
      fail(failure)
    } finally {
      setBusy(null)
    }
  }

  useImperativeHandle(ref, () => ({
    start() {
      headingRef.current?.scrollIntoView?.({ block: 'nearest' })
      if (draft) fieldRef.current?.focus()
      else getDraft()
    },
  }))

  // Keep the text and send it against the latest version (after checking it still fits).
  async function keepText() {
    setBusy('reload')
    try {
      const fresh = await reloadCase()
      if (!fresh) return
      setConflict(null)
      setDraft((d) => ({ ...d, version: fresh.version }))
      setNotice({
        kind: 'info',
        text: `Your text is kept and will be sent against version ${fresh.version}. Check it still matches the case, then mark it as sent.`,
      })
      focusLater('field')
    } catch (failure) {
      fail(failure)
    } finally {
      setBusy(null)
    }
  }

  async function send(event) {
    event.preventDefault()
    const problem = validateUpdate(text, draft.max_length)
    setError(problem)
    if (problem) {
      fieldRef.current?.focus()
      return
    }
    setBusy('send')
    setNotice(null)
    setConflict(null)
    try {
      const sent = await api(`${path}/messages`, { method: 'POST', body: updateBody(text, draft.version) })
      onCase(sent.case, draft.version)
      setDraft(null)
      setText('')
      setNotice({ kind: 'ok', text: 'Update logged as sent. It is on the timeline. Nothing was emailed or texted: sending is simulated.' })
      focusLater('notice')
    } catch (failure) {
      fail(failure)
    } finally {
      setBusy(null)
    }
  }

  function discard() {
    setDraft(null)
    setText('')
    setError(null)
    setConflict(null)
    setNotice(null)
  }

  const choices = (
    <div className="form-actions update-choices">
      <button type="button" className="btn btn-quiet btn-small" onClick={getDraft} disabled={Boolean(busy)}>
        {busy === 'draft' ? 'Drafting…' : 'Get a new draft'}
      </button>
      <button type="button" className="btn btn-quiet btn-small" onClick={keepText} disabled={Boolean(busy)}>
        {busy === 'reload' ? 'Reloading…' : 'Keep my text'}
      </button>
    </div>
  )

  return (
    <section className="case-card update-card" aria-labelledby="update-heading">
      <div className="card-head">
        <h2 id="update-heading" ref={headingRef}>
          Customer update
        </h2>
        <span className="update-sim">Simulated</span>
      </div>
      <p className="muted form-hint update-lede">
        A draft from the case&apos;s template, using only case data. Edit it, then mark it as sent: it is recorded on the timeline,
        but nothing is actually emailed or texted.
      </p>

      <div className="notice-slot" ref={noticeRef} tabIndex={-1}>
        {conflict && (
          <Banner kind="warn">
            <p>
              <strong>Not sent.</strong> {conflict.message} Your text is kept. Get a new draft so the update matches the case, or keep
              your text and check it.
            </p>
            {choices}
          </Banner>
        )}
        {notice && <Banner kind={notice.kind}>{notice.text}</Banner>}
      </div>

      {!draft ? (
        <div className="form-actions">
          <button type="button" className="btn btn-quiet" onClick={getDraft} disabled={Boolean(busy)}>
            {busy === 'draft' ? 'Drafting…' : 'Draft an update'}
          </button>
        </div>
      ) : (
        <form onSubmit={send} noValidate className="update-form">
          {stale && (
            <Banner kind="info">
              <p>
                {changedBy(lastChangeBy(data.timeline), user)} changed this case after the draft was made (version {draft.version} →{' '}
                {data.version}), so the draft may no longer match it.
              </p>
              {choices}
            </Banner>
          )}
          <div className="field">
            <label htmlFor={FIELD_ID}>
              Message to {data.customer.name}
              {edited && <span className="muted"> (edited)</span>}
            </label>
            <textarea
              ref={fieldRef}
              id={FIELD_ID}
              rows={7}
              value={text}
              maxLength={draft.max_length + 200}
              onChange={(e) => {
                setText(e.target.value)
                if (error) setError(null)
                if (notice?.kind !== 'error') setNotice(null)
              }}
              aria-invalid={error ? 'true' : undefined}
              aria-describedby={`${FIELD_ID}-meta${error ? ` ${FIELD_ID}-error` : ''}`}
            />
            {error && (
              <p className="field-error" id={`${FIELD_ID}-error`}>
                {error}
              </p>
            )}
            <p className="muted char-count update-meta" id={`${FIELD_ID}-meta`}>
              {text.trim().length} / {draft.max_length} · Template: {templateText(draft.template_key)} · from version {draft.version}
            </p>
          </div>
          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={Boolean(busy)}>
              {busy === 'send' ? 'Saving…' : 'Mark as sent'}
            </button>
            {!stale && !conflict && (
              <button type="button" className="btn btn-quiet" onClick={getDraft} disabled={Boolean(busy)}>
                {busy === 'draft' ? 'Drafting…' : 'New draft'}
              </button>
            )}
            <button type="button" className="btn btn-quiet" onClick={discard} disabled={Boolean(busy)}>
              Discard
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
