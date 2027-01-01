import type { InputHTMLAttributes } from 'react'

type Opt = { value: string; label: string }
export function Select({ id, label, value, onChange, options, any }: { id: string; label: string; value: string | null | undefined; onChange: (v: string) => void; options: Opt[]; any?: string }) {
  return <div className="fld"><label htmlFor={id}>{label}</label>
    <select id={id} value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
      {any !== undefined && <option value="">{any}</option>}
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select></div>
}
export function Input({ id, label, onValue, ...p }: { id: string; label: string; onValue: (v: string) => void } & InputHTMLAttributes<HTMLInputElement>) {
  return <div className="fld"><label htmlFor={id}>{label}</label><input id={id} {...p} onChange={(e) => onValue(e.target.value)} /></div>
}
