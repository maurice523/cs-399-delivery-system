import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'
import { AUTH_RETRY } from './authRetry.js'

const AuthContext = createContext(null)

// 'cloudflare_access' when deployed: Cloudflare signs people in before the page loads.
export const ACCESS_LOGIN = import.meta.env.VITE_AUTH_MODE === 'cloudflare_access'

// user: undefined while checking the session, null when signed out.
// Only a 401 means signed out. Any other failure (a 5xx from Cloudflare, no network) leaves
// the user as they were and asks again shortly; `unreachable` says so meanwhile.
export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined)
  const [authError, setAuthError] = useState(null)
  const [unreachable, setUnreachable] = useState(null)

  useEffect(() => {
    let stopped = false
    let timer = null
    const check = async (attempt) => {
      try {
        const me = await api('/api/auth/me')
        if (stopped) return
        setUnreachable(null)
        setUser(me)
      } catch (e) {
        if (stopped) return
        if (e.status === 401) {
          setUnreachable(null)
          setAuthError(e.message)
          setUser(null)
          return
        }
        setUnreachable(e.message)
        const delays = AUTH_RETRY.delaysMs
        timer = setTimeout(() => check(attempt + 1), delays[Math.min(attempt, delays.length - 1)])
      }
    }
    check(0)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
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

  const value = useMemo(
    () => ({ user, authError, unreachable, login, logout, expire }),
    [user, authError, unreachable, login, logout, expire],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  return useContext(AuthContext)
}
