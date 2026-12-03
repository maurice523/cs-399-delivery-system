import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import { caseStatusText, ownerText, typeLabel } from '../cases/format.js'
import { TICKET_CATEGORIES } from '../cases/labels.js'
import { EMPTY_TICKET, TICKET_TEXT_MAX, openCaseFor, sentimentSummary, ticketBody, validateTicket } from '../cases/ticket.js'
import TopBar from '../components/TopBar.jsx'
import { Banner, StatusTag } from '../components/ui.jsx'

const FIELDS = ['tracking_number', 'category', 'customer_text']
const IDS = { tracking_number: 'ticket-tracking', category: 'ticket-category', customer_text: 'ticket-text' }

function errorProps(errors, name) {
  return errors[name] ? { 'aria-invalid': 'true', 'aria-describedby': `${IDS[name]}-error` } : {}
}

function FieldError({ name, errors }) {
  if (!errors[name]) return null
  return (
    <p className="field-error" id={`${IDS[name]}-error`}>
      {errors[name]}
    </p>
  )
}

function Result({ result, headingRef, onAnother }) {
  const { case: opened, ticket } = result
  const tone = sentimentSummary(ticket.sentiment, opened.sentiment.enabled)
  return (
    <section className="case-card ticket-result" aria-labelledby="ticket-result-heading">
      <h2 id="ticket-result-heading" ref={headingRef} tabIndex={-1}>
        {result.opened_case ? 'Ticket filed. It opened a new case.' : 'Ticket filed. It joined the open case.'}
      </h2>
      <dl className="case-facts ticket-facts">
        <div>
          <dt>Case</dt>
          <dd>
            <Link to={`/cases/${opened.id}`} className="case-link">
              {typeLabel(opened.type)} · {opened.tracking_number}
            </Link>
          </dd>
        </div>
        <div>
          <dt>Customer</dt>
          <dd>{opened.customer.name}</dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>
            <StatusTag status={`case-${opened.status}`}>{caseStatusText(opened)}</StatusTag>
          </dd>
        </div>
        <div>
          <dt>Owner</dt>
          <dd className={opened.owner ? undefined : 'muted'}>{ownerText(opened)}</dd>
        </div>
        <div>
          <dt>Score</dt>
          <dd>
            <strong>{opened.score}</strong> <span className="muted">of 100</span>
          </dd>
        </div>
        <div>
          <dt>Customer&apos;s tone</dt>
          <dd className={tone.analyzed ? undefined : 'muted'}>{tone.text}</dd>
        </div>
      </dl>
      <div className="form-actions">
        <Link to={`/cases/${opened.id}`} className="btn btn-primary">
          Open the case
        </Link>
        <button type="button" className="btn btn-quiet" onClick={onAnother}>
          File another ticket
        </button>
      </div>
    </section>
  )
}

/** Customer service and the manager log what a customer said about an order (POST /api/tickets). */
export default function NewTicket() {
  const { expire } = useAuth()
  const [form, setForm] = useState(EMPTY_TICKET)
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [openRows, setOpenRows] = useState(null)
  const resultRef = useRef(null)
  const failureRef = useRef(null)

  // The open cases, so the form can say a ticket will join one instead of opening a new case.
  useEffect(() => {
    api('/api/exceptions?view=all_open')
      .then((queue) => setOpenRows(queue.rows))
      .catch(() => setOpenRows(null))
  }, [])

  const existing = openCaseFor(openRows, form.tracking_number)

  function change(name, value) {
    setForm((f) => ({ ...f, [name]: value }))
    if (errors[name]) setErrors((e) => ({ ...e, [name]: undefined }))
  }

  async function submit(event) {
    event.preventDefault()
    setFailure(null)
    const found = validateTicket(form)
    setErrors(found)
    const first = FIELDS.find((name) => found[name])
    if (first) {
      document.getElementById(IDS[first])?.focus()
      return
    }
    setBusy(true)
    try {
      const created = await api('/api/tickets', { method: 'POST', body: ticketBody(form) })
      setResult(created)
      setTimeout(() => resultRef.current?.focus(), 0)
    } catch (error) {
      if (error.status === 401) expire()
      else if (error.status === 404) {
        setErrors({ tracking_number: `No order has the tracking number ${ticketBody(form).tracking_number}. Check it with the customer.` })
        document.getElementById(IDS.tracking_number)?.focus()
      } else {
        setFailure(error.message)
        setTimeout(() => failureRef.current?.focus(), 0)
      }
    } finally {
      setBusy(false)
    }
  }

  function another() {
    setResult(null)
    setForm(EMPTY_TICKET)
    setErrors({})
    setTimeout(() => document.getElementById(IDS.tracking_number)?.focus(), 0)
  }

  return (
    <>
      <TopBar />
      <main className="page ticket-page">
        <h1>New customer ticket</h1>
        <p className="muted page-lede">
          Log what a customer told you about an order. The ticket joins the order&apos;s open case, or opens a new one, and its tone counts
          toward the case&apos;s score.
        </p>

        {result ? (
          <Result result={result} headingRef={resultRef} onAnother={another} />
        ) : (
          <form className="case-card ticket-form" onSubmit={submit} noValidate aria-busy={busy}>
            {failure && (
              <Banner ref={failureRef} focusable>
                {failure}
              </Banner>
            )}
            <div className="field">
              <label htmlFor={IDS.tracking_number}>Tracking number</label>
              <input
                id={IDS.tracking_number}
                className="tracking"
                value={form.tracking_number}
                onChange={(e) => change('tracking_number', e.target.value)}
                placeholder="TRK-ABC123"
                autoComplete="off"
                spellCheck={false}
                {...errorProps(errors, 'tracking_number')}
              />
              <FieldError name="tracking_number" errors={errors} />
              {existing && !errors.tracking_number && (
                <p className="form-hint ticket-existing">
                  This order has an open case:{' '}
                  <Link to={`/cases/${existing.id}`}>
                    {typeLabel(existing.type)}, {caseStatusText(existing).toLowerCase()}, {ownerText(existing)}
                  </Link>
                  . The ticket will join it.
                </p>
              )}
            </div>

            <fieldset className="field" {...errorProps(errors, 'category')}>
              <legend>What is the problem?</legend>
              <div className="radio-row">
                {TICKET_CATEGORIES.map((category, index) => (
                  <label className="radio" key={category}>
                    <input
                      type="radio"
                      id={index === 0 ? IDS.category : undefined}
                      name="category"
                      value={category}
                      checked={form.category === category}
                      onChange={() => change('category', category)}
                    />
                    {typeLabel(category)}
                  </label>
                ))}
              </div>
              <FieldError name="category" errors={errors} />
            </fieldset>

            <div className="field">
              <label htmlFor={IDS.customer_text}>The customer&apos;s words</label>
              <p className="muted form-hint" id={`${IDS.customer_text}-hint`}>
                Paste or type what they said, as they said it. The sentiment model reads it.
              </p>
              <textarea
                id={IDS.customer_text}
                rows={5}
                value={form.customer_text}
                onChange={(e) => change('customer_text', e.target.value)}
                aria-describedby={errors.customer_text ? `${IDS.customer_text}-error` : `${IDS.customer_text}-hint`}
                aria-invalid={errors.customer_text ? 'true' : undefined}
              />
              <p className="muted char-count">
                {form.customer_text.trim().length} of {TICKET_TEXT_MAX} characters
              </p>
              <FieldError name="customer_text" errors={errors} />
            </div>

            <div className="form-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? 'Filing and reading the tone…' : 'File ticket'}
              </button>
              {busy && <span className="muted form-hint">The tone check can take up to 15 seconds.</span>}
            </div>
          </form>
        )}
      </main>
    </>
  )
}
