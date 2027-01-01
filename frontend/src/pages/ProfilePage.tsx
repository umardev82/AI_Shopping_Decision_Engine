import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, message, type Preferences, type Profile, type Search } from '../api'
import { Input, Select } from '../components/Fields'
import { budgetText, label, toNumber, when } from '../format'
import { saveMine, useApp } from '../state'

const list = (xs: string[]) => xs.map((value) => ({ value, label: value }))
const flip = <T,>(a: T[] | undefined, v: T, on: boolean) => (on ? [...new Set([...(a ?? []), v])] : (a ?? []).filter((x) => x !== v))

export function ProfilePage() {
  const { options: o, toast, session, setSession, clearCompare } = useApp()
  const [d, setD] = useState<Profile>()
  const [p, setP] = useState<Preferences>({ photo_retention_hours: 24 })
  const [last, setLast] = useState<Search>()
  const [hide, setHide] = useState<string[]>([])
  const [brand, setBrand] = useState('')
  const [ask, setAsk] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const load = useCallback(() => api<Profile>('/profile').then((x) => { setD(x); setP(x.preferences); setErr('') }, (e) => setErr(message(e))), [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { if (session) api<Search>(`/search/${session}`).then(setLast, () => undefined) }, [session])
  const up = (x: Partial<Preferences>) => setP((v) => ({ ...v, ...x }))
  const act = async (f: () => Promise<unknown>, done?: string) => {
    setBusy(true)
    try { await f(); if (done) toast(done) } catch (e) { toast(message(e)) } finally { setBusy(false) }
  }
  const put = (x: Preferences, done: string) => act(async () => { const r = await api<Profile>('/profile', { method: 'PUT', json: x }); setD(r); setP(r.preferences) }, done)
  const save = (e: FormEvent) => { e.preventDefault(); void put(p, 'Preferences saved') }

  const it = last?.intent, shoe = ['formal_shoes', 'sneakers', 'sandals'].includes(it?.category ?? '')
  const found: [string, string, Partial<Preferences> | null][] = it ? [
    ...(it.detected?.country === 'detected' ? [['country', `Shops in ${it.country === 'AE' ? 'UAE' : 'Pakistan'}`, { country: it.country }] as [string, string, Partial<Preferences>]] : []),
    ...(it.style ? [['style', `Likes ${it.style} style`, { styles: flip(p.styles, it.style, true) }] as [string, string, Partial<Preferences>]] : []),
    ...(it.color ? [['color', `Likes ${label(o?.colors, it.color).toLowerCase()}`, { colors: flip(p.colors, it.color, true) }] as [string, string, Partial<Preferences>]] : []),
    ...(it.size && it.detected?.size !== 'profile' ? [['size', `Wears ${shoe ? 'shoe' : 'clothing'} size ${it.size}`, shoe ? { shoe_size: it.size } : { clothing_size: it.size }] as [string, string, Partial<Preferences>]] : []),
    ...(budgetText(it.budget) ? [['budget', `Budget for this search: ${budgetText(it.budget)}`, null] as [string, string, null]] : []),
  ].filter(([k]) => !hide.includes(k)) as [string, string, Partial<Preferences> | null][] : []

  const download = () => act(async () => {
    const x = await api<object>('/profile/export')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([JSON.stringify(x, null, 2)], { type: 'application/json' }))
    a.download = 'my-shopping-data.json'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  })
  const wipe = () => act(async () => { await api('/profile', { method: 'DELETE' }); setSession(null); saveMine(null); clearCompare(); setLast(undefined); setAsk(false); await load() }, 'All your data was deleted')

  if (!d || !o) return <div className="wrap band"><h2>Profile and preferences</h2><p className={err ? 'err' : 'mut'} role={err ? 'alert' : undefined}>{err || 'Loading…'}</p></div>
  const brands = [...new Set([...d.known_brands, ...(p.brands ?? [])])]
  return <div className="wrap band"><h2>Profile and preferences</h2>
    <p className="mut" style={{ marginTop: 6 }}>Everything here is optional. Preferences help with ranking. They never hide a product.</p>
    <div className="cols">
      <form className="sect" onSubmit={save}><h3>Your preferences</h3>
        <div className="fgrid">
          <Select id="p-country" label="Country" any="Not set" value={p.country} options={o.countries.map((c) => ({ value: String(c.code), label: String(c.name) }))} onChange={(v) => up({ country: (v || null) as Preferences['country'] })} />
          <Select id="p-shoe" label="Shoe size (EU)" any="Not set" value={p.shoe_size} options={list(['36', '37', '38', '39', '40', '41', '42', '43', '44', '45', '46'])} onChange={(v) => up({ shoe_size: v || null })} />
          <Select id="p-top" label="Clothing size" any="Not set" value={p.clothing_size} options={list(['XS', 'S', 'M', 'L', 'XL', 'XXL'])} onChange={(v) => up({ clothing_size: v || null })} />
        </div>
        <div className="sect"><span className="lbl">Style</span><div className="boxes">{o.styles.map((s) => <label key={s.value}><input type="checkbox" checked={p.styles?.includes(s.value as never) ?? false} onChange={(e) => up({ styles: flip(p.styles, s.value as never, e.target.checked) })} /> {s.label}</label>)}</div></div>
        <div className="sect"><span className="lbl">Favorite colors</span><div className="boxes">{o.colors.map((s) => <label key={s.value}><input type="checkbox" checked={p.colors?.includes(s.value as never) ?? false} onChange={(e) => up({ colors: flip(p.colors, s.value as never, e.target.checked) })} /> {s.label}</label>)}</div></div>
        <div className="sect"><span className="lbl">Preferred brands</span><div className="boxes">{brands.map((b) => <label key={b}><input type="checkbox" checked={p.brands?.includes(b) ?? false} onChange={(e) => up({ brands: flip(p.brands, b, e.target.checked) })} /> {b}</label>)}</div>
          <div className="rf" style={{ maxWidth: 380, marginTop: 12 }}><Input id="p-brand" label="Add another brand" maxLength={80} value={brand} onValue={setBrand} /><button className="btn" type="button" style={{ alignSelf: 'flex-end' }} disabled={!brand.trim()} onClick={() => { up({ brands: flip(p.brands, brand.trim(), true) }); setBrand('') }}>Add</button></div></div>
        <div className="sect fgrid" style={{ maxWidth: 420 }}><Select id="p-keep" label="Delete try-on photos after" value={String(p.photo_retention_hours ?? 24)} options={[{ value: '1', label: '1 hour' }, { value: '24', label: '24 hours' }, { value: '168', label: '7 days' }]} onChange={(v) => up({ photo_retention_hours: toNumber(v) as 24 })} /></div>
        <div className="sect"><button className="btn pri" type="submit" disabled={busy}>Save preferences</button></div>
      </form>
      <div>
        <div className="sect"><h3>From your last search</h3><ul className="inf">{found.map(([k, t, x]) => <li key={k}><span>{t}</span><span className="ract">{x && <button className="btn" type="button" disabled={busy} onClick={() => { void put({ ...d.preferences, ...x }, 'Saved to your preferences'); setHide([...hide, k]) }}>Keep</button>}<button className="btn" type="button" onClick={() => setHide([...hide, k])}>Dismiss</button></span></li>)}{!found.length && <li className="mut">Nothing to suggest right now.</li>}</ul></div>
        <div className="sect"><h3>Photos and data</h3>
          <p className="note">{d.photos_stored && d.photo_expires_at ? `${d.photos_stored} try-on photo${d.photos_stored > 1 ? 's are' : ' is'} stored. The last one is deleted by ${when(d.photo_expires_at)}.` : 'No try-on photo is stored right now.'}</p>
          <div className="ract" style={{ marginTop: 12 }}><button className="btn" type="button" disabled={busy || !d.photos_stored} onClick={() => act(async () => { await api('/profile/photo', { method: 'DELETE' }); await load() }, 'Photos deleted')}>Delete my photos</button><button className="btn" type="button" disabled={busy} onClick={download}>Download my data</button><button className="btn" type="button" onClick={() => setAsk(true)}>Delete all my data</button></div>
          {ask && <div className="note" style={{ marginTop: 12 }}><p><b>Delete your preferences, searches and photos?</b> This can't be undone.</p><div className="ract" style={{ marginTop: 10 }}><button className="btn pri" type="button" disabled={busy} onClick={wipe}>Delete everything</button><button className="btn" type="button" onClick={() => setAsk(false)}>Cancel</button></div></div>}
        </div>
      </div>
    </div></div>
}
