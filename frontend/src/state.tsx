import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type Options } from './api'

type Picked = { session: string; ids: string[] }
type State = {
  options?: Options
  optionsError: boolean
  session: string | null
  setSession: (id: string | null) => void
  compare: Picked | null
  toggleCompare: (session: string, id: string, on: boolean) => void
  clearCompare: () => void
  toast: (t: string) => void
}
const Ctx = createContext<State | null>(null)

const load = <T,>(k: string): T | null => {
  try { return JSON.parse(sessionStorage.getItem(k) ?? 'null') as T | null } catch { return null }
}
const save = (k: string, v: unknown) => {
  try { if (v == null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, JSON.stringify(v)) } catch { /* storage is off */ }
}

/** Filter values the visitor added. Kept in this browser only. */
export type Mine = Partial<Record<string, string[]>>
export const loadMine = (): Mine => {
  try {
    const x = JSON.parse(localStorage.getItem('my_filters') ?? '{}') as Mine
    return Object.fromEntries(Object.entries(x ?? {}).filter(([, v]) => Array.isArray(v) && v.every((t) => typeof t === 'string')))
  } catch { return {} }
}
export const saveMine = (m: Mine | null) => {
  try { if (m) localStorage.setItem('my_filters', JSON.stringify(m)); else localStorage.removeItem('my_filters') } catch { /* storage is off */ }
}

export function AppState({ children }: { children: ReactNode }) {
  const [options, setOptions] = useState<Options>()
  const [optionsError, setErr] = useState(false)
  const [session, setS] = useState<string | null>(() => load('session'))
  const [compare, setC] = useState<Picked | null>(() => load('compare'))
  const [msg, setMsg] = useState<{ t: string } | null>(null)

  useEffect(() => { api<Options>('/options').then(setOptions, () => setErr(true)) }, [])
  useEffect(() => { save('compare', compare) }, [compare])
  useEffect(() => {
    if (!msg) return
    const h = setTimeout(() => setMsg(null), 3500)
    return () => clearTimeout(h)
  }, [msg])

  const toast = useCallback((t: string) => setMsg({ t }), [])
  const setSession = useCallback((id: string | null) => { save('session', id); setS(id) }, [])
  const clearCompare = useCallback(() => setC(null), [])
  const toggleCompare = useCallback((s: string, id: string, on: boolean) => {
    // Products are compared inside one search, so a new search starts a new list.
    const ids = compare?.session === s ? compare.ids : []
    if (on && ids.length >= 5) return toast('You can compare up to 5 products')
    const next = on ? [...new Set([...ids, id])] : ids.filter((x) => x !== id)
    setC(next.length ? { session: s, ids: next } : null)
  }, [compare, toast])

  const v = useMemo(() => ({ options, optionsError, session, setSession, compare, toggleCompare, clearCompare, toast }),
    [options, optionsError, session, setSession, compare, toggleCompare, clearCompare, toast])
  return <Ctx value={v}>{children}<div role="status">{msg && <div className="toast">{msg.t}</div>}</div></Ctx>
}

export function useApp(): State {
  const s = use(Ctx)
  if (!s) throw new Error('useApp must be used inside AppState')
  return s
}
