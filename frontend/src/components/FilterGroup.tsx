import { useState } from 'react'

export type Choice = { value: string; label: string; custom?: boolean }

/** One row of choices. Pick one, pick it again to clear it, or add your own. */
export function FilterGroup({ id, label, options, value, onChange, onAdd, maxLength = 30, limit = 99, swatch, placeholder }: {
  id: string; label: string; options: Choice[]; value: Choice | null; onChange: (c: Choice | null) => void
  onAdd?: (text: string) => void; maxLength?: number; limit?: number; swatch?: (v: string) => string | undefined; placeholder?: string
}) {
  const [all, setAll] = useState(false)
  const [adding, setAdding] = useState(false)
  const [text, setText] = useState('')
  const shown = all ? options : options.filter((o, i) => i < limit || o.custom || o.value === value?.value)
  const add = () => {
    const t = text.trim()
    if (!t) return
    const same = options.find((o) => o.label.toLowerCase() === t.toLowerCase())
    if (same) onChange(same)
    else onAdd?.(t)
    setText('')
    setAdding(false)
  }
  return <div className="fg" role="group" aria-labelledby={`${id}-l`}>
    <span className="lbl" id={`${id}-l`}>{label}</span>
    <div className="picks">
      {shown.map((o) => {
        const on = o.value === value?.value, dot = swatch?.(o.value)
        return <button key={o.value} type="button" className="pick" aria-pressed={on} onClick={() => onChange(on ? null : o)}>
          {dot && <i style={{ background: dot }} aria-hidden="true" />}{o.label}</button>
      })}
      {options.length > shown.length && <button type="button" className="pick more" onClick={() => setAll(true)}>Show all {options.length}</button>}
      {onAdd && !adding && <button type="button" className="pick more" aria-label={`Add your own: ${label}`} onClick={() => setAdding(true)}>+ Add new</button>}
      {onAdd && adding && <span className="addb">
        <input autoFocus id={`${id}-new`} aria-label={`New ${label.toLowerCase()}`} maxLength={maxLength} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } if (e.key === 'Escape') setAdding(false) }} />
        <button type="button" className="btn" disabled={!text.trim()} onClick={add}>Add</button>
        <button type="button" className="btn link" onClick={() => { setAdding(false); setText('') }}>Cancel</button></span>}
    </div>
  </div>
}
