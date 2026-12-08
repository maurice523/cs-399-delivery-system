import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './auth.jsx'
import TopBar from './components/TopBar.jsx'
import Case from './pages/Case.jsx'
import Dashboard from './pages/Dashboard.jsx'
import DashboardCases from './pages/DashboardCases.jsx'
import Driver from './pages/Driver.jsx'
import Import from './pages/Import.jsx'
import Login from './pages/Login.jsx'
import Manager from './pages/Manager.jsx'
import NewTicket from './pages/NewTicket.jsx'
import Queue from './pages/Queue.jsx'
import { homePath, STAFF_ROLES, TICKET_ROLES } from './roles.js'

// The voice lab only exists in development: in a production build this is null and the page's code is left out.
const VoiceLab = import.meta.env.DEV ? lazy(() => import('./pages/VoiceLab.jsx')) : null

// While the session is being checked; if the server can't be reached, says so (auth.jsx keeps asking).
function Loading() {
  const { unreachable } = useAuth()
  if (unreachable) {
    return (
      <p className="page-note" role="status" data-unreachable>
        Can&apos;t reach the server, retrying…
      </p>
    )
  }
  return <p className="page-note">Loading…</p>
}

// Signed in, but the app has no page for this role. Shown instead of redirecting, so it can't loop.
function NoPage() {
  return (
    <>
      <TopBar />
      <main className="page">
        <p className="page-note">There is no page for your account&apos;s role yet. Ask the manager to check your access.</p>
      </main>
    </>
  )
}

function Home() {
  const { user } = useAuth()
  if (user === undefined) return <Loading />
  const home = homePath(user)
  return home ? <Navigate to={home} replace /> : <NoPage />
}

function RequireRole({ roles, children }) {
  const { user } = useAuth()
  if (user === undefined) return <Loading />
  if (user === null) return <Navigate to="/login" replace />
  if (!roles.includes(user.role)) {
    const home = homePath(user)
    return home ? <Navigate to={home} replace /> : <NoPage />
  }
  return children
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Login />} />
      <Route
        path="/queue"
        element={
          <RequireRole roles={STAFF_ROLES}>
            <Queue />
          </RequireRole>
        }
      />
      <Route
        path="/cases/:id"
        element={
          <RequireRole roles={STAFF_ROLES}>
            <Case />
          </RequireRole>
        }
      />
      <Route
        path="/tickets/new"
        element={
          <RequireRole roles={TICKET_ROLES}>
            <NewTicket />
          </RequireRole>
        }
      />
      <Route
        path="/dashboard"
        element={
          <RequireRole roles={['manager']}>
            <Dashboard />
          </RequireRole>
        }
      />
      <Route
        path="/dashboard/cases"
        element={
          <RequireRole roles={['manager']}>
            <DashboardCases />
          </RequireRole>
        }
      />
      <Route
        path="/import"
        element={
          <RequireRole roles={['manager']}>
            <Import />
          </RequireRole>
        }
      />
      <Route
        path="/orders"
        element={
          <RequireRole roles={['manager']}>
            <Manager />
          </RequireRole>
        }
      />
      <Route path="/manager" element={<Navigate to="/orders" replace />} />
      <Route
        path="/driver"
        element={
          <RequireRole roles={['driver']}>
            <Driver />
          </RequireRole>
        }
      />
      {VoiceLab && (
        <Route
          path="/voice-lab"
          element={
            <Suspense fallback={<Loading />}>
              <VoiceLab />
            </Suspense>
          }
        />
      )}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
