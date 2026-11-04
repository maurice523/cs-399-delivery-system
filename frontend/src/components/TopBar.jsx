import { useAuth } from '../auth.jsx'

export default function TopBar() {
  const { user, logout } = useAuth()
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <span className="brand">Routewise</span>
        <span className="topbar-user">
          {user?.name} <span className="topbar-role">({user?.role})</span>
        </span>
        <button className="btn btn-onink" onClick={logout}>
          Sign out
        </button>
      </div>
    </header>
  )
}
