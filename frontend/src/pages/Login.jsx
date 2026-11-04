import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { ACCESS_LOGIN, homePath, useAuth } from '../auth.jsx'
import { Banner } from '../components/ui.jsx'

// Shortcuts for the demo accounts. Turn them off with VITE_SHOW_DEMO_LOGINS=false.
const SHOW_DEMO = import.meta.env.VITE_SHOW_DEMO_LOGINS !== 'false'
const DEMO_PASSWORD = import.meta.env.VITE_DEMO_PASSWORD || 'demo1234'
const DEMO_ACCOUNTS = [
  { label: 'Jamal', note: 'Manager', email: 'jamal@demo.test' },
  { label: 'Driver 1', email: 'driver1@demo.test' },
  { label: 'Driver 2', email: 'driver2@demo.test' },
  { label: 'Driver 3', email: 'driver3@demo.test' },
  { label: 'Driver 4', email: 'driver4@demo.test' },
]

export default function Login() {
  const { user, authError, login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to={homePath(user)} replace />

  if (ACCESS_LOGIN) {
    // Cloudflare Access already asked for a sign-in, so reaching this page means our
    // list of people doesn't include that email (or the session needs refreshing).
    return (
      <main className="login">
        <h1 className="login-title">Routewise</h1>
        <Banner>{authError || 'Please sign in again.'}</Banner>
        <p>
          <a href="/cdn-cgi/access/logout">Sign out and use another email</a>
        </p>
      </main>
    )
  }

  async function submit(address, secret) {
    setBusy(true)
    setError(null)
    try {
      await login(address, secret)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <h1 className="login-title">Routewise</h1>
      <p className="muted">Sign in to see your orders.</p>

      <form
        className="login-form"
        onSubmit={(event) => {
          event.preventDefault()
          submit(email, password)
        }}
      >
        <label htmlFor="email">Email</label>
        <input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error && <Banner>{error}</Banner>}
        <button className="btn btn-primary btn-big" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>

      {SHOW_DEMO && (
        <section className="demo-logins" aria-labelledby="demo-heading">
          <h2 id="demo-heading">Demo accounts</h2>
          <p className="muted">One tap signs you in. The password for all of them is {DEMO_PASSWORD}.</p>
          <ul>
            {DEMO_ACCOUNTS.map((account) => (
              <li key={account.email}>
                <button className="btn btn-quiet" disabled={busy} onClick={() => submit(account.email, DEMO_PASSWORD)}>
                  {account.label}
                  {account.note && <span className="muted"> ({account.note})</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  )
}
