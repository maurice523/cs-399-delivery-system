import { useState } from 'react'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import TopBar from '../components/TopBar.jsx'
import { Banner, Empty, Pips, STATUSES, STATUS_LABELS, StatusTag, formatWhen } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

function driverStateText(driver) {
  if (driver.state === 'out') return `Out with ${driver.out_count}`
  if (driver.state === 'returning') return 'Returning'
  if (driver.state === 'full') return `Full, ${driver.assigned_count} of ${driver.max_orders}`
  return `Free, ${driver.assigned_count} of ${driver.max_orders}`
}

// A pending order that has had a failed delivery attempt is a redelivery: auto-assign hands it out
// before any other pending order (backend repo.PENDING_LINE).
function isRedelivery(order) {
  return order.status === 'pending' && order.last_outcome === 'failed'
}

// "Not delivered by Ana at 3:15 PM.", leaving out whichever of the driver and the time is missing.
function notDeliveredText(order) {
  const who = order.last_attempt_driver_name ? ` by ${order.last_attempt_driver_name}` : ''
  const when = order.last_attempt_at ? ` at ${formatWhen(order.last_attempt_at)}` : ''
  return `Not delivered${who}${when}.`
}

function Row({ order, note, tag, children }) {
  return (
    <li className="row" data-status={order.status}>
      <div className="row-id">
        <strong className="tracking">{order.tracking_number}</strong>
        <span className="muted">{formatWhen(order.created_at)}</span>
        {tag && (
          <span className="row-tag">
            <StatusTag status="under-review">{tag}</StatusTag>
          </span>
        )}
      </div>
      <div className="row-where">
        <span>{order.customer_name}</span>
        <span className="muted">
          {order.address}, {order.city}
        </span>
      </div>
      <div className="row-what">
        <span>{order.package_description}</span>
        <span className="muted">{order.weight_kg} kg</span>
      </div>
      <div className="row-actions">{children}</div>
      {note && <p className="row-note">{note}</p>}
    </li>
  )
}

// Pick one of the drivers who can take an order right now, then confirm.
function AssignControl({ order, drivers, current, label, emptyText, busy, onAssign }) {
  const open = drivers.filter((d) => d.state === 'free' && d.id !== current)
  const [pick, setPick] = useState('')
  const chosen = open.some((d) => String(d.id) === pick) ? pick : open[0] ? String(open[0].id) : ''
  const selectId = `driver-for-${order.id}`
  if (!open.length) return <span className="muted">{emptyText}</span>
  return (
    <>
      <label className="sr-only" htmlFor={selectId}>
        Driver for {order.tracking_number}
      </label>
      <select id={selectId} value={chosen} onChange={(e) => setPick(e.target.value)}>
        {open.map((d) => (
          <option key={d.id} value={d.id}>
            {d.name} ({d.assigned_count} of {d.max_orders})
          </option>
        ))}
      </select>
      <button className="btn btn-primary" disabled={!chosen || busy} onClick={() => onAssign(Number(chosen))}>
        {label}
      </button>
    </>
  )
}

function Section({ title, count, action, children }) {
  return (
    <section className="section">
      <div className="section-head">
        <h2>
          {title} <span className="count">{count}</span>
        </h2>
        {action}
      </div>
      {children}
    </section>
  )
}

export default function Manager() {
  const { expire } = useAuth()
  const { data, error, refresh } = usePolling(() => Promise.all([api('/api/orders'), api('/api/drivers')]))
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)

  async function act(request, successText) {
    setBusy(true)
    setNotice(null)
    try {
      const result = await request()
      if (successText) setNotice({ kind: 'ok', text: successText(result) })
    } catch (e) {
      if (e.status === 401) expire()
      else setNotice({ kind: 'error', text: e.message })
    } finally {
      setBusy(false)
      refresh()
    }
  }

  const post = (path, body) => () => api(path, { method: 'POST', body })

  if (!data) {
    return (
      <>
        <TopBar />
        <main className="page">{error ? <Banner>{error}</Banner> : <p className="page-note">Loading…</p>}</main>
      </>
    )
  }

  const [orders, drivers] = data
  const byStatus = (status) => orders.filter((o) => o.status === status)
  const pending = byStatus('pending')
  const review = byStatus('under-review')
  const assigned = byStatus('assigned')
  const out = byStatus('out-for-delivery')

  return (
    <>
      <TopBar />
      <main className="page">
        {error && <Banner>{error} Showing the last data we got.</Banner>}
        {notice && <Banner kind={notice.kind}>{notice.text}</Banner>}

        <h1 className="sr-only">Orders</h1>
        <ul className="summary" aria-label="Orders by status">
          {STATUSES.map((status) => (
            <li key={status}>
              <StatusTag status={status}>
                {STATUS_LABELS[status]} <strong>{byStatus(status).length}</strong>
              </StatusTag>
            </li>
          ))}
        </ul>

        <div className="demo-reset">
          <button
            className="btn btn-danger"
            disabled={busy}
            onClick={() => {
              if (!window.confirm('Reset Seed Data?\n\nThis deletes every order and delivery and starts again with the 20 demo orders (12 assigned, 8 pending).')) return
              act(post('/api/orders/reset-demo'), (r) => `Demo data restored: ${r.counts.assigned ?? 0} assigned, ${r.counts.pending ?? 0} pending.`)
            }}
          >
            Reset Seed Data
          </button>
          <button
            className="btn btn-danger"
            disabled={busy}
            onClick={() => {
              if (!window.confirm('Reset No Data?\n\nThis deletes every order, case, ticket and event and leaves none. Staff, drivers and customers stay. New orders will come from the store website.')) return
              act(post('/api/orders/reset-empty'), () => 'All orders and cases deleted. Orders placed on the store website will appear here.')
            }}
          >
            Reset No Data
          </button>
        </div>

        <ul className="drivers" aria-label="Drivers">
          {drivers.map((d) => (
            <li key={d.id} className="driver" data-state={d.state}>
              <strong>{d.name}</strong>
              <span className="muted">{d.vehicle}</span>
              <Pips max={d.max_orders} assigned={d.assigned_count} out={d.out_count} />
              <span>{driverStateText(d)}</span>
            </li>
          ))}
        </ul>

        <Section
          title="Pending"
          count={pending.length}
          action={
            <button
              className="btn btn-quiet"
              disabled={busy || !pending.length}
              onClick={() =>
                act(post('/api/orders/auto-assign'), (r) =>
                  r.assigned ? `Assigned ${r.assigned} ${r.assigned === 1 ? 'order' : 'orders'}.` : 'No free drivers right now.',
                )
              }
            >
              Auto-assign now
            </button>
          }
        >
          {pending.length ? (
            <ul className="rows">
              {pending.map((o) => (
                <Row
                  key={o.id}
                  order={o}
                  tag={isRedelivery(o) ? 'Redelivery' : null}
                  note={
                    isRedelivery(o)
                      ? `${notDeliveredText(o)} Redeliveries go to the next free driver before other pending orders.`
                      : null
                  }
                >
                  <AssignControl
                    order={o}
                    drivers={drivers}
                    label="Assign"
                    emptyText="No free drivers"
                    busy={busy}
                    onAssign={(driverId) =>
                      act(post(`/api/orders/${o.id}/assign`, { driver_id: driverId }), () => `Assigned ${o.tracking_number}.`)
                    }
                  />
                </Row>
              ))}
            </ul>
          ) : (
            <Empty>No pending orders. Orders wait here when every driver is full, out or returning.</Empty>
          )}
        </Section>

        <Section title="Under review" count={review.length}>
          {review.length ? (
            <ul className="rows">
              {review.map((o) => (
                <Row
                  key={o.id}
                  order={o}
                  note={`${notDeliveredText(o)} ${
                    o.last_failure_reason ? `Reason: ${o.last_failure_reason}` : 'No reason given.'
                  }`}
                >
                  <button
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={() => act(post(`/api/orders/${o.id}/requeue`), () => `${o.tracking_number} is back in the queue.`)}
                  >
                    Return to pending
                  </button>
                </Row>
              ))}
            </ul>
          ) : (
            <Empty>Nothing under review. Deliveries that drivers mark as not delivered show up here.</Empty>
          )}
        </Section>

        <Section title="Assigned" count={assigned.length}>
          {assigned.length ? (
            <ul className="rows">
              {assigned.map((o) => (
                <Row key={o.id} order={o} note={`With ${o.driver_name}`}>
                  <AssignControl
                    order={o}
                    drivers={drivers}
                    current={o.driver_id}
                    label="Move"
                    emptyText="No other driver is free"
                    busy={busy}
                    onAssign={(driverId) =>
                      act(post(`/api/orders/${o.id}/assign`, { driver_id: driverId }), () => `Moved ${o.tracking_number}.`)
                    }
                  />
                  <button
                    className="btn btn-quiet"
                    disabled={busy}
                    onClick={() => act(post(`/api/orders/${o.id}/unassign`), () => `${o.tracking_number} is back in pending.`)}
                  >
                    Unassign
                  </button>
                </Row>
              ))}
            </ul>
          ) : (
            <Empty>No assigned orders waiting for a driver to start.</Empty>
          )}
        </Section>

        <Section title="Out for delivery" count={out.length}>
          {out.length ? (
            <ul className="rows">
              {out.map((o) => (
                <Row key={o.id} order={o} note={`On the road with ${o.driver_name}`} />
              ))}
            </ul>
          ) : (
            <Empty>No deliveries on the road.</Empty>
          )}
        </Section>
      </main>
    </>
  )
}
