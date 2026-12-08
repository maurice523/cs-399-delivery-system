import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { ACCESS_LOGIN, useAuth } from '../auth.jsx'
import { Banner } from '../components/ui.jsx'

// Shortcuts for the demo accounts. Turn them off with VITE_SHOW_DEMO_LOGINS=false.
const SHOW_DEMO = import.meta.env.VITE_SHOW_DEMO_LOGINS !== 'false'
const DEMO_PASSWORD = import.meta.env.VITE_DEMO_PASSWORD || 'demo1234'
const DEMO_GROUPS = [
  { title: 'Manager', accounts: [{ label: 'Jamal', email: 'jamal@demo.test' }] },
  {
    title: 'Dispatchers',
    accounts: [
      { label: 'Dana', email: 'dana@demo.test' },
      { label: 'Marcus', email: 'marcus@demo.test' },
      { label: 'Priya', email: 'priya@demo.test' },
    ],
  },
  {
    title: 'Customer service',
    accounts: [
      { label: 'Lena', email: 'lena@demo.test' },
      { label: 'Omar', email: 'omar@demo.test' },
    ],
  },
  {
    title: 'Drivers',
    accounts: [1, 2, 3, 4].map((n) => ({ label: `Driver ${n}`, email: `driver${n}@demo.test` })),
  },
]

export default function Login() {
  const { user, authError, unreachable, login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace /> // the home route picks the page for the role

  // The session check couldn't reach the server (not a 401): nobody is known to be signed out yet.
  if (user === undefined && unreachable) {
    return (
      <main className="login">
        <h1 className="login-title">Routewise</h1>
        <p className="page-note" role="status" data-unreachable>
          Can&apos;t reach the server, retrying…
        </p>
      </main>
    )
  }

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
      <p className="muted">Sign in to see your work.</p>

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
          {DEMO_GROUPS.map((group) => (
            <div key={group.title} className="demo-group">
              <h3>{group.title}</h3>
              <ul>
                {group.accounts.map((account) => (
                  <li key={account.email}>
                    <button className="btn btn-quiet" disabled={busy} onClick={() => submit(account.email, DEMO_PASSWORD)}>
                      {account.label}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      {/* A plain link, not a router Link: /docs/ is a static page outside the app (frontend/public/docs/). */}
      <footer className="login-footer">
        <a className="btn btn-quiet" href="/docs/">
          Look at our architecture
        </a>
      </footer>
    </main>
  )
}
