import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { homePath, useAuth } from './auth.jsx'
import Driver from './pages/Driver.jsx'
import Login from './pages/Login.jsx'
import Manager from './pages/Manager.jsx'

// The voice lab only exists in development: in a production build this is null and the page's code is left out.
const VoiceLab = import.meta.env.DEV ? lazy(() => import('./pages/VoiceLab.jsx')) : null

function Loading() {
  return <p className="page-note">Loading…</p>
}

function Home() {
  const { user } = useAuth()
  if (user === undefined) return <Loading />
  return <Navigate to={user ? homePath(user) : '/login'} replace />
}

function RequireRole({ role, children }) {
  const { user } = useAuth()
  if (user === undefined) return <Loading />
  if (user === null) return <Navigate to="/login" replace />
  if (user.role !== role) return <Navigate to={homePath(user)} replace />
  return children
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Login />} />
      <Route
        path="/manager"
        element={
          <RequireRole role="manager">
            <Manager />
          </RequireRole>
        }
      />
      <Route
        path="/driver"
        element={
          <RequireRole role="driver">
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
