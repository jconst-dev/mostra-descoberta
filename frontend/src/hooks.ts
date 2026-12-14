import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

/** Loads data for a set of dependencies; keeps data across reloads but never shows another key's data. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const key = JSON.stringify(deps)
  const loadRef = useRef(load)
  useEffect(() => { loadRef.current = load })
  const [nonce, setNonce] = useState(0)
  const [state, setState] = useState<{ key: string; run: number; data: T | null; error: ApiError | null }>({ key: '', run: -1, data: null, error: null })
  useEffect(() => {
    let live = true
    loadRef.current().then(
      data => { if (live) setState({ key, run: nonce, data, error: null }) },
      (e: unknown) => {
        const error = e instanceof ApiError ? e : new ApiError(0, 'unknown', String(e))
        if (live) setState(s => ({ key, run: nonce, data: s.key === key ? s.data : null, error }))
      },
    )
    return () => { live = false }
  }, [key, nonce])
  const reload = useCallback(() => setNonce(n => n + 1), [])
  const same = state.key === key
  return { data: same ? state.data : null, error: same ? state.error : null, loading: !same || state.run !== nonce, reload }
}

export type StreamState = 'connecting' | 'live' | 'offline'

/** SSE subscription with automatic reconnection (EventSource retries; we add a backoff on hard errors). */
export function useEventStream(eventId: number | null, onEvent: (topic: string) => void) {
  const [state, setState] = useState<StreamState>('connecting')
  const cb = useRef(onEvent)
  useEffect(() => { cb.current = onEvent }, [onEvent])
  useEffect(() => {
    if (eventId == null) return
    let es: EventSource | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let delay = 1000
    let closed = false
    const topics = ['evaluation.created', 'alert.created', 'alert.ended', 'notification.created']
    const open = () => {
      es = new EventSource(`/api/v1/events/${eventId}/stream`)
      es.addEventListener('ready', () => { setState('live'); delay = 1000 })
      for (const t of topics) es.addEventListener(t, () => cb.current(t))
      es.addEventListener('session-ended', () => { es?.close(); setState('offline') })
      es.onerror = () => {
        setState('offline')
        if (es?.readyState === EventSource.CLOSED && !closed) {
          timer = setTimeout(open, delay)
          delay = Math.min(delay * 2, 30000)
        }
      }
    }
    open()
    return () => { closed = true; es?.close(); clearTimeout(timer) }
  }, [eventId])
  return state
}

export function useOnline() {
  const [online, setOnline] = useState(navigator.onLine)
  useEffect(() => {
    const on = () => setOnline(true), off = () => setOnline(false)
    window.addEventListener('online', on); window.addEventListener('offline', off)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off) }
  }, [])
  return online
}
