import { useEffect, useRef, useState } from 'react'

import { checkCustomDeadline, deadlinePresets, showEastern, toLocalInput } from './deadlines.js'

// Stands in for an online shop. It does one thing: send a new order to Routewise.
// Same-origin by default; set VITE_API_BASE_URL when the API is on another domain.
const BASE = import.meta.env.VITE_API_BASE_URL || ''
const INTAKE_KEY = import.meta.env.VITE_INTAKE_API_KEY // optional; visible to anyone who opens the site
const KEY_HEADER = INTAKE_KEY ? { 'x-intake-key': INTAKE_KEY } : {}

const SEGMENTS = { key_account: 'Key account', business: 'Business', occasional: 'Occasional' }
const GUEST = ''

const between = (min, max, what) => (value) =>
  value.length < min || value.length > max ? `${what} must be ${min} to ${max} characters.` : null

// The same rules the API enforces, so mistakes show up before sending.
const FIELDS = [
  { name: 'customer_name', label: 'Customer name', autoComplete: 'name', check: between(2, 100, 'Name') },
  {
    name: 'customer_phone',
    label: 'Phone number',
    type: 'tel',
    autoComplete: 'tel',
    check: (v) => (/^[0-9 +()-]{7,20}$/.test(v) ? null : 'Use 7 to 20 digits, spaces, + - ( ).'),
  },
  { name: 'address', label: 'Street address', autoComplete: 'street-address', check: between(5, 200, 'Address') },
  { name: 'city', label: 'City', autoComplete: 'address-level2', check: between(2, 100, 'City') },
  { name: 'package_description', label: 'What is in the package?', check: between(2, 200, 'Description') },
  {
    name: 'weight_kg',
    label: 'Weight (kg)',
    type: 'number',
    inputMode: 'decimal',
    step: '0.1',
    check: (v) => (v !== '' && Number(v) > 0 && Number(v) <= 100 ? null : 'Enter a weight above 0 and up to 100 kg.'),
  },
]
const EMPTY = Object.fromEntries(FIELDS.map((f) => [f.name, '']))

const pick = (list) => list[Math.floor(Math.random() * list.length)]
function sampleOrder() {
  const first = ['Maya', 'Omar', 'Priya', 'Lucas', 'Aiko', 'Nora', 'Tomás', 'Zainab']
  const last = ['Reyes', 'Haddad', 'Patel', 'Novak', 'Tanaka', 'Okafor', 'Lindqvist', 'Brooks']
  const streets = ['Maple St', 'Harbor Rd', 'Elm Ave', 'Cedar Ln', 'Park Blvd', 'Mill Rd', 'Oak Dr']
  const cities = ['Allentown', 'Newark', 'Elizabeth', 'Trenton', 'Philadelphia', 'Cherry Hill', 'Yonkers']
  const things = ['Running shoes', 'Desk lamp', 'Board game', 'Coffee beans', 'Phone case', 'Houseplant', 'Yoga mat', 'Books']
  return {
    customer_name: `${pick(first)} ${pick(last)}`,
    customer_phone: `+1 609-555-${String(Math.floor(Math.random() * 10000)).padStart(4, '0')}`,
    address: `${10 + Math.floor(Math.random() * 990)} ${pick(streets)}`,
    city: pick(cities),
    package_description: pick(things),
    weight_kg: String((0.3 + Math.random() * 12).toFixed(1)),
  }
}

function CustomerPicker({ customers, loadError, value, onChange, error }) {
  const chosen = customers?.find((c) => String(c.id) === value)
  return (
    <div className="field">
      <label htmlFor="customer">Customer</label>
      <select
        id="customer"
        name="customer"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby="customer-note"
      >
        <option value={GUEST}>New / guest customer</option>
        {Object.entries(SEGMENTS).map(([segment, label]) => {
          const group = (customers || []).filter((c) => c.segment === segment)
          return group.length ? (
            <optgroup key={segment} label={`${label}s`}>
              {group.map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.name}
                </option>
              ))}
            </optgroup>
          ) : null
        })}
      </select>
      <p className="note" id="customer-note">
        {chosen ? (
          <>
            <span className={`badge badge-${chosen.segment}`}>{SEGMENTS[chosen.segment]}</span> Name and phone come from
            the customer&apos;s account.
          </>
        ) : loadError ? (
          "Saved customers couldn't be loaded, so this is a guest order."
        ) : (
          'A guest order has no customer account, so it has no segment.'
        )}
      </p>
      {error && <p className="error">{error}</p>}
    </div>
  )
}

function DeadlinePicker({ now, choice, onChoice, custom, onCustom, error }) {
  const presets = deadlinePresets(now)
  return (
    <fieldset className="field choices" aria-describedby={error ? 'deadline-error' : undefined}>
      <legend>Deliver by</legend>
      {presets.map((p) => (
        <label className="choice" key={p.id}>
          <input type="radio" name="deadline" value={p.id} checked={choice === p.id} onChange={() => onChoice(p.id)} />
          <span>
            {p.label}
            {p.id === 'default' && <span className="muted"> (default)</span>}
            <span className="when">{showEastern(p.at || p.shows)}</span>
          </span>
        </label>
      ))}
      <label className="choice">
        <input type="radio" name="deadline" value="custom" checked={choice === 'custom'} onChange={() => onChoice('custom')} />
        <span>Pick a date and time</span>
      </label>
      {choice === 'custom' && (
        <input
          type="datetime-local"
          aria-label="Deliver by (your local time)"
          name="deadline_custom"
          value={custom}
          min={toLocalInput(now)}
          onChange={(e) => onCustom(e.target.value)}
          aria-invalid={Boolean(error)}
        />
      )}
      {error && (
        <p className="error" id="deadline-error">
          {error}
        </p>
      )}
    </fieldset>
  )
}

/** The deadline to send (ISO), null for the API's default, or { error }. */
function chosenDeadline(choice, custom, now) {
  if (choice === 'default') return null
  if (choice === 'custom') {
    const problem = checkCustomDeadline(custom, now)
    return problem ? { error: problem } : new Date(custom).toISOString()
  }
  const preset = deadlinePresets(now).find((p) => p.id === choice)
  if (!preset) return { error: 'It is too close to 5 PM now. Pick another deadline.' }
  return preset.at.toISOString()
}

export default function App() {
  const [values, setValues] = useState(EMPTY)
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [placed, setPlaced] = useState(null)
  const [customers, setCustomers] = useState(null)
  const [customersError, setCustomersError] = useState(false)
  const [customerId, setCustomerId] = useState(GUEST)
  const [deadline, setDeadline] = useState('default')
  const [customDeadline, setCustomDeadline] = useState('')
  const [now, setNow] = useState(() => new Date())
  const [copied, setCopied] = useState(false)
  const formRef = useRef(null)

  useEffect(() => {
    let live = true
    fetch(`${BASE}/api/intake/customers`, { headers: KEY_HEADER })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((list) => live && setCustomers(list))
      .catch(() => live && setCustomersError(true))
    return () => {
      live = false
    }
  }, [])

  // Keep "In 2 hours" and "Today by 5 PM" current while the form is open.
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 30_000)
    return () => clearInterval(timer)
  }, [])

  const customer = customers?.find((c) => String(c.id) === customerId) || null

  const set = (name, value) => {
    setValues((v) => ({ ...v, [name]: value }))
    setErrors((e) => ({ ...e, [name]: null }))
  }

  function pickCustomer(id) {
    setCustomerId(id)
    setErrors((e) => ({ ...e, customer: null, customer_name: null, customer_phone: null }))
    const found = customers?.find((c) => String(c.id) === id)
    setValues((v) => ({
      ...v,
      customer_name: found ? found.name : '',
      customer_phone: found ? found.phone || '' : '',
    }))
  }

  async function submit(event) {
    event.preventDefault()
    const trimmed = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim()]))
    const found = {}
    for (const field of FIELDS) {
      const problem = field.check(trimmed[field.name])
      if (problem) found[field.name] = problem
    }
    const at = new Date()
    const promisedBy = chosenDeadline(deadline, customDeadline, at)
    if (promisedBy?.error) found.deadline = promisedBy.error
    setErrors(found)
    setFormError(null)
    const firstBad = FIELDS.find((f) => found[f.name])
    if (firstBad) {
      formRef.current.elements[firstBad.name].focus()
      return
    }
    if (found.deadline) return

    const payload = { ...trimmed, weight_kg: Number(trimmed.weight_kg) }
    if (customer) payload.customer_id = customer.id
    if (promisedBy) payload.promised_by = promisedBy

    setBusy(true)
    try {
      const response = await fetch(`${BASE}/api/intake/orders`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', ...KEY_HEADER },
        body: JSON.stringify(payload),
      })
      const body = await response.json().catch(() => null)
      if (response.status === 201) {
        setPlaced({ ...body, customer_name: payload.customer_name, segment: customer?.segment || null })
        setCopied(false)
        setValues(EMPTY)
        setCustomerId(GUEST)
        setDeadline('default')
        setCustomDeadline('')
      } else if (response.status === 422 && Array.isArray(body?.detail)) {
        // The server's per-field messages, shown next to the matching fields.
        const fromServer = {}
        for (const item of body.detail) {
          const name = item.loc[item.loc.length - 1]
          const key = name === 'promised_by' ? 'deadline' : name === 'customer_id' ? 'customer' : name
          fromServer[key] = item.msg
        }
        setErrors(fromServer)
        if (!Object.keys(fromServer).length) setFormError('The order was not accepted. Check the details and try again.')
      } else {
        setFormError(typeof body?.detail === 'string' ? body.detail : 'The order was not accepted. Try again.')
      }
    } catch {
      setFormError("Can't reach Routewise. Check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  async function copyTracking() {
    try {
      await navigator.clipboard.writeText(placed.tracking_number)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  if (placed) {
    return (
      <main className="shell">
        <p className="brand">Demo shop · deliveries by Routewise</p>
        <h1>Order placed</h1>
        <section className="receipt" aria-labelledby="tracking-label">
          <p className="receipt-label" id="tracking-label">
            Tracking number
          </p>
          <div className="tracking-row">
            <strong className="tracking">{placed.tracking_number}</strong>
            <button type="button" className="btn btn-quiet btn-small" onClick={copyTracking}>
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <dl className="facts">
            <div>
              <dt>Deliver by</dt>
              <dd>{placed.promised_by ? showEastern(new Date(placed.promised_by)) : 'Not set'}</dd>
            </div>
            <div>
              <dt>Customer</dt>
              <dd>
                {placed.customer_name}{' '}
                {placed.segment ? (
                  <span className={`badge badge-${placed.segment}`}>{SEGMENTS[placed.segment]}</span>
                ) : (
                  <span className="muted">(guest)</span>
                )}
              </dd>
            </div>
            <div>
              <dt>Driver</dt>
              <dd>
                {placed.status === 'assigned'
                  ? 'A driver has been assigned to it.'
                  : 'Waiting for a driver with room to take it.'}
              </dd>
            </div>
          </dl>
        </section>
        <p className="muted">Quote the tracking number if you contact customer service about this order.</p>
        <button className="btn btn-primary" onClick={() => setPlaced(null)}>
          Place another order
        </button>
      </main>
    )
  }

  return (
    <main className="shell">
      <p className="brand">Demo shop · deliveries by Routewise</p>
      <h1>Place an order</h1>
      <p className="muted">Enter the delivery details. Routewise gets the order as soon as you send it.</p>

      <form ref={formRef} onSubmit={submit} noValidate>
        <CustomerPicker
          customers={customers}
          loadError={customersError}
          value={customerId}
          onChange={pickCustomer}
          error={errors.customer}
        />
        {FIELDS.map((field) => {
          const fromAccount = Boolean(customer) && (field.name === 'customer_name' || (field.name === 'customer_phone' && customer.phone))
          return (
            <div className="field" key={field.name}>
              <label htmlFor={field.name}>{field.label}</label>
              <input
                id={field.name}
                name={field.name}
                type={field.type || 'text'}
                inputMode={field.inputMode}
                step={field.step}
                autoComplete={field.autoComplete}
                value={values[field.name]}
                readOnly={fromAccount}
                onChange={(e) => set(field.name, e.target.value)}
                aria-invalid={Boolean(errors[field.name])}
                aria-describedby={errors[field.name] ? `${field.name}-error` : undefined}
              />
              {errors[field.name] && (
                <p className="error" id={`${field.name}-error`}>
                  {errors[field.name]}
                </p>
              )}
            </div>
          )
        })}

        <DeadlinePicker
          now={now}
          choice={deadline}
          onChoice={(id) => {
            setDeadline(id)
            setErrors((e) => ({ ...e, deadline: null }))
          }}
          custom={customDeadline}
          onCustom={(v) => {
            setCustomDeadline(v)
            setErrors((e) => ({ ...e, deadline: null }))
          }}
          error={errors.deadline}
        />

        {formError && (
          <p className="error form-error" role="alert">
            {formError}
          </p>
        )}

        <div className="actions">
          <button className="btn btn-primary" disabled={busy}>
            {busy ? 'Sending…' : 'Place order'}
          </button>
          <button
            type="button"
            className="btn btn-quiet"
            disabled={busy}
            onClick={() => {
              // Keeps a chosen customer's name and phone; fills the rest.
              const sample = sampleOrder()
              setValues((v) => (customer ? { ...sample, customer_name: v.customer_name, customer_phone: v.customer_phone } : sample))
              setErrors({})
              setFormError(null)
            }}
          >
            Fill with sample data
          </button>
        </div>
      </form>
    </main>
  )
}
