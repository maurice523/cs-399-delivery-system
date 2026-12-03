import { useRef, useState } from 'react'

// Stands in for an online shop. It does one thing: send a new order to Routewise.
// Same-origin by default; set VITE_API_BASE_URL when the API is on another domain.
const BASE = import.meta.env.VITE_API_BASE_URL || ''
const INTAKE_KEY = import.meta.env.VITE_INTAKE_API_KEY // optional; visible to anyone who opens the site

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
  const cities = ['Waltham', 'Cambridge', 'Newton', 'Somerville', 'Medford', 'Brookline']
  const things = ['Running shoes', 'Desk lamp', 'Board game', 'Coffee beans', 'Phone case', 'Houseplant', 'Yoga mat', 'Books']
  return {
    customer_name: `${pick(first)} ${pick(last)}`,
    customer_phone: `+1 617-555-${String(Math.floor(Math.random() * 10000)).padStart(4, '0')}`,
    address: `${10 + Math.floor(Math.random() * 990)} ${pick(streets)}`,
    city: pick(cities),
    package_description: pick(things),
    weight_kg: String((0.3 + Math.random() * 12).toFixed(1)),
  }
}

export default function App() {
  const [values, setValues] = useState(EMPTY)
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [placed, setPlaced] = useState(null)
  const formRef = useRef(null)

  const set = (name, value) => {
    setValues((v) => ({ ...v, [name]: value }))
    setErrors((e) => ({ ...e, [name]: null }))
  }

  async function submit(event) {
    event.preventDefault()
    const trimmed = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim()]))
    const found = {}
    for (const field of FIELDS) {
      const problem = field.check(trimmed[field.name])
      if (problem) found[field.name] = problem
    }
    setErrors(found)
    setFormError(null)
    const firstBad = FIELDS.find((f) => found[f.name])
    if (firstBad) {
      formRef.current.elements[firstBad.name].focus()
      return
    }

    setBusy(true)
    try {
      const response = await fetch(`${BASE}/api/intake/orders`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', ...(INTAKE_KEY ? { 'x-intake-key': INTAKE_KEY } : {}) },
        body: JSON.stringify({ ...trimmed, weight_kg: Number(trimmed.weight_kg) }),
      })
      const body = await response.json().catch(() => null)
      if (response.status === 201) {
        setPlaced(body)
        setValues(EMPTY)
      } else if (response.status === 422 && Array.isArray(body?.detail)) {
        // The server's per-field messages, shown next to the matching fields.
        const fromServer = {}
        for (const item of body.detail) fromServer[item.loc[item.loc.length - 1]] = item.msg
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

  if (placed) {
    return (
      <main className="shell">
        <h1>Order placed</h1>
        <p>
          Your tracking number is <strong className="tracking">{placed.tracking_number}</strong>.
        </p>
        <p className="muted">
          {placed.status === 'assigned'
            ? 'A driver has been assigned to it.'
            : 'It is waiting for a driver with room to take it.'}
        </p>
        <button className="btn btn-primary" onClick={() => setPlaced(null)}>
          Place another order
        </button>
      </main>
    )
  }

  return (
    <main className="shell">
      <h1>Place an order</h1>
      <p className="muted">Enter the delivery details. Routewise gets the order as soon as you send it.</p>

      <form ref={formRef} onSubmit={submit} noValidate>
        {FIELDS.map((field) => (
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
        ))}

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
              setValues(sampleOrder())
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
