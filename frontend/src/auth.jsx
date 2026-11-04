import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'

const AuthContext = createContext(null)

// 'cloudflare_access' when deployed: Cloudflare signs people in before the page loads.
export const ACCESS_LOGIN = import.meta.env.VITE_AUTH_MODE === 'cloudflare_access'

export function homePath(user) {
  return user.role === 'manager' ? '/manager' : '/driver'
}

// user: undefined while checking the session, null when signed out.
export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined)
  const [authError, setAuthError] = useState(null)

  useEffect(() => {
    api('/api/auth/me')
      .then(setUser)
      .catch((e) => {
        setAuthError(e.message)
        setUser(null)
      })
  }, [])

  const login = useCallback(async (email, password) => {
    const signedIn = await api('/api/auth/login', { method: 'POST', body: { email, password } })
    setUser(signedIn)
    return signedIn
  }, [])

  const logout = useCallback(async () => {
    if (ACCESS_LOGIN) {
      window.location.href = '/cdn-cgi/access/logout'
      return
    }
    try {
      await api('/api/auth/logout', { method: 'POST' })
    } finally {
      setUser(null)
    }
  }, [])

  const expire = useCallback(() => setUser(null), [])

  const value = useMemo(() => ({ user, authError, login, logout, expire }), [user, authError, login, logout, expire])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}
