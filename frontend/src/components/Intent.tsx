import { useState } from 'react'
import type { Intent } from '../api'
import { GENDERS, intentChips, toNumber } from '../format'
import { useApp } from '../state'
import { Input, Select } from './Fields'

export function Chips({ intent }: { intent: Intent }) {
  const { options } = useApp()
  return <div className="chips">{intentChips(intent, options).map(([k, v]) => <span className="chip" key={k}><em>{k}</em><b>{v}</b></span>)}</div>
}

export function EditIntent({ intent, busy, onApply, onCancel }: { intent: Intent; busy: boolean; onApply: (i: Intent) => void; onCancel: () => void }) {
  const { options: o } = useApp()
  const [it, set] = useState<Intent>(intent)
  const [err, setErr] = useState('')
  const up = (p: Partial<Intent>) => set((x) => ({ ...x, ...p, detected: { ...x.detected, ...Object.fromEntries(Object.keys(p).map((k) => [k, 'chosen'])) } }))
  const b: NonNullable<Intent['budget']> = it.budget ?? { currency: 'PKR' }
  if (!o) return null
  return (
    <form className="panel" style={{ boxShadow: 'none', border: '1px solid var(--line)' }} onSubmit={(e) => {
      e.preventDefault()
      if (b.min != null && b.max != null && b.min > b.max) return setErr('The minimum budget is higher than the maximum.')
      onApply(it)
    }}>
      <h3>Correct what we understood</h3>
      <div className="fgrid">
        <Select id="e-cat" label="Category" any="Any" value={it.category} options={o.categories} onChange={(v) => up({ category: (v || null) as Intent['category'], ...(v ? { item: null } : {}) })} />
        {!it.category && <Input id="e-item" label="Other item" maxLength={40} value={it.item ?? ''} onValue={(v) => up({ item: v || null })} />}
        <Select id="e-sea" label="Season" any="Any" value={it.season} options={o.seasons} onChange={(v) => up({ season: (v || null) as Intent['season'] })} />
        <Select id="e-col" label="Color" any="Any" value={it.color} options={o.colors} onChange={(v) => up({ color: (v || null) as Intent['color'] })} />
        <Select id="e-occ" label="Occasion" any="Any" value={it.occasion} options={o.occasions} onChange={(v) => up({ occasion: (v || null) as Intent['occasion'] })} />
        <Select id="e-sty" label="Style" any="Any" value={it.style} options={o.styles} onChange={(v) => up({ style: (v || null) as Intent['style'] })} />
        <Select id="e-gen" label="For" any="Anyone" value={it.gender} options={GENDERS} onChange={(v) => up({ gender: (v || null) as Intent['gender'] })} />
        <Input id="e-min" label="Budget min" type="number" min="0" value={b.min ?? ''} onValue={(v) => up({ budget: { ...b, min: toNumber(v) } })} />
        <Input id="e-max" label="Budget max" type="number" min="1" value={b.max ?? ''} onValue={(v) => up({ budget: { ...b, max: toNumber(v) } })} />
        <Select id="e-cur" label="Currency" value={b.currency} options={o.currencies.map((c) => ({ value: c, label: c }))} onChange={(v) => up({ budget: { ...b, currency: v as 'PKR' } })} />
        <Select id="e-country" label="Country" value={it.country} options={o.countries.map((c) => ({ value: String(c.code), label: String(c.name) }))} onChange={(v) => up({ country: v as Intent['country'], city: null })} />
        <Input id="e-size" label="Size" maxLength={10} value={it.size ?? ''} onValue={(v) => up({ size: v.toUpperCase() || null })} />
        <Input id="e-brand" label="Brand" maxLength={80} value={it.brand ?? ''} onValue={(v) => up({ brand: v || null })} />
        <Select id="e-mode" label="Match" value={it.match_mode} options={[{ value: 'similar', label: 'Similar is fine' }, { value: 'exact', label: 'Exact product' }]} onChange={(v) => up({ match_mode: v as Intent['match_mode'] })} />
      </div>
      <label className="okc"><input type="checkbox" checked={it.size_required !== false} onChange={(e) => up({ size_required: e.target.checked })} /> My size must be available</label>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="ract" style={{ marginTop: 14 }}><button className="btn pri" type="submit" disabled={busy}>Search again</button><button className="btn" type="button" onClick={onCancel}>Cancel</button></div>
    </form>
  )
}
