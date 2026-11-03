import { useState } from 'react'
import { api } from '../api.js'
import { useAuth } from '../auth.jsx'
import TopBar from '../components/TopBar.jsx'
import { Banner, Empty, Pips, StatusTag, formatWhen } from '../components/ui.jsx'
import { usePolling } from '../usePolling.js'

function Stop({ order, children }) {
  return (
    <li className="stop" data-status={order.status}>
      <div className="stop-head">
        <strong className="tracking">{order.tracking_number}</strong>
        <StatusTag status={order.status} />
      </div>
      <p className="stop-name">{order.customer_name}</p>
      <p>
        {order.address}, {order.city}
      </p>
      <p className="muted">
        {order.package_description}, {order.weight_kg} kg
      </p>
      <p>
        <a href={`tel:${order.customer_phone}`}>{order.customer_phone}</a>
      </p>
      {children}
    </li>
  )
}

export default function Driver() {
  const { expire } = useAuth()
  const { data: board, error, refresh, setData } = usePolling(() => api('/api/me/orders'))
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [declining, setDeclining] = useState(null) // the stop whose "not delivered" form is open
  const [reason, setReason] = useState('')

  async function act(request) {
    setBusy(true)
    setNotice(null)
    try {
      setData(await request())
      setDeclining(null)
      setReason('')
    } catch (e) {
      if (e.status === 401) expire()
      else {
        setNotice({ kind: 'error', text: e.message })
        refresh()
      }
    } finally {
      setBusy(false)
    }
  }

  const startDelivery = () => act(() => api('/api/me/start-delivery', { method: 'POST' }))
  const report = (deliveryId, success, why) =>
    act(() => api(`/api/deliveries/${deliveryId}/result`, { method: 'POST', body: { success, reason: why || null } }))

  if (!board) {
    return (
      <>
        <TopBar />
        <main className="page">{error ? <Banner>{error}</Banner> : <p className="page-note">Loading…</p>}</main>
      </>
    )
  }

  const { driver, assigned, out_for_delivery: out, history } = board

  return (
    <>
      <TopBar />
      <main className="page driver-page">
        {error && <Banner>{error} Showing the last data we got.</Banner>}
        {notice && <Banner kind={notice.kind}>{notice.text}</Banner>}

        <header className="driver-head">
          <h1>{driver.name}</h1>
          <p className="muted">
            {driver.vehicle}, {driver.license_plate}
          </p>
          <p className="driver-load">
            <Pips max={driver.max_orders} assigned={driver.assigned_count} out={driver.out_count} />
            {driver.state === 'out'
              ? `${driver.out_count} out for delivery`
              : `${driver.assigned_count} of ${driver.max_orders} orders`}
          </p>
        </header>

        {out.length > 0 && (
          <section className="section">
            <h2>
              Out for delivery <span className="count">{out.length}</span>
            </h2>
            <ul className="stops">
              {out.map((o) => (
                <Stop key={o.id} order={o}>
                  {declining === o.delivery_id ? (
                    <div className="decline">
                      <label htmlFor={`why-${o.id}`}>What happened? (optional)</label>
                      <textarea id={`why-${o.id}`} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
                      <div className="stop-actions">
                        <button className="btn btn-danger btn-big" disabled={busy} onClick={() => report(o.delivery_id, false, reason)}>
                          Confirm not delivered
                        </button>
                        <button className="btn btn-quiet btn-big" disabled={busy} onClick={() => setDeclining(null)}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="stop-actions">
                      <button className="btn btn-success btn-big" disabled={busy} onClick={() => report(o.delivery_id, true)}>
                        Delivered
                      </button>
                      <button
                        className="btn btn-danger btn-big"
                        disabled={busy}
                        onClick={() => {
                          setDeclining(o.delivery_id)
                          setReason('')
                        }}
                      >
                        Not delivered
                      </button>
                    </div>
                  )}
                </Stop>
              ))}
            </ul>
          </section>
        )}

        {out.length === 0 && (
          <section className="section">
            <h2>
              Assigned <span className="count">{assigned.length}</span>
            </h2>
            {assigned.length ? (
              <ul className="stops">
                {assigned.map((o) => (
                  <Stop key={o.id} order={o} />
                ))}
              </ul>
            ) : (
              <Empty>No orders yet. New orders arrive here on their own while you have room for them.</Empty>
            )}
          </section>
        )}

        {out.length === 0 && assigned.length > 0 && (
          <div className="dock">
            <button className="btn btn-primary btn-big btn-wide" disabled={busy} onClick={startDelivery}>
              Start delivery ({assigned.length})
            </button>
          </div>
        )}

        <section className="section">
          <h2>Recent deliveries</h2>
          {history.length ? (
            <ul className="history">
              {history.map((h) => (
                <li key={h.delivery_id} data-status={h.outcome === 'success' ? 'completed' : 'under-review'}>
                  <div>
                    <strong className="tracking">{h.tracking_number}</strong>
                    <span className="muted">
                      {' '}
                      {h.customer_name}, {formatWhen(h.finished_at)}
                    </span>
                    {h.failure_reason && <p className="muted">Reason: {h.failure_reason}</p>}
                  </div>
                  <StatusTag status={h.outcome === 'success' ? 'completed' : 'under-review'}>
                    {h.outcome === 'success' ? 'Delivered' : 'Not delivered'}
                  </StatusTag>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>Nothing delivered yet.</Empty>
          )}
        </section>
      </main>
    </>
  )
}
