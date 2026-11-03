import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from './auth.jsx'

// Loads on mount, then every few seconds while the tab is visible, so changes made
// in another browser show up without a refresh.
export function usePolling(load, intervalMs = 3000) {
  const { expire } = useAuth()
  const [state, setState] = useState({ data: null, error: null })
  const loadRef = useRef(load)
  useEffect(() => {
    loadRef.current = load
  })

  const refresh = useCallback(async () => {
    try {
      const data = await loadRef.current()
      setState({ data, error: null })
    } catch (error) {
      if (error.status === 401) expire()
      else setState((previous) => ({ ...previous, error: error.message }))
    }
  }, [expire])

  useEffect(() => {
    refresh()
    const timer = setInterval(() => {
      if (!document.hidden) refresh()
    }, intervalMs)
    return () => clearInterval(timer)
  }, [refresh, intervalMs])

  const setData = useCallback((data) => setState({ data, error: null }), [])
  return { ...state, refresh, setData }
}
