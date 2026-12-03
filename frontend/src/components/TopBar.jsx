import { NavLink } from 'react-router-dom'
import { useAuth } from '../auth.jsx'
import { isStaff, navFor, roleLabel } from '../roles.js'

export default function TopBar() {
  const { user, logout } = useAuth()
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <span className="brand">Routewise</span>
        {isStaff(user) && (
          <nav className="topnav" aria-label="Main">
            {navFor(user.role).map((item) => (
              <NavLink key={item.to} to={item.to}>
                {item.label}
              </NavLink>
            ))}
          </nav>
        )}
        <span className="topbar-user">
          {user?.name} <span className="topbar-role">· {roleLabel(user?.role)}</span>
        </span>
        <button className="btn btn-onink" onClick={logout}>
          Sign out
        </button>
      </div>
    </header>
  )
}
