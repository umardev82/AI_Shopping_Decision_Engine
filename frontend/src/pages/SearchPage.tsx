import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, message, type Priority, type Search, type SearchRequest } from '../api'
import { HEX } from '../components/Art'
import { Input, Select } from '../components/Fields'
import { FilterGroup, type Choice } from '../components/FilterGroup'
import { GENDERS, PRIORITIES, toNumber } from '../format'
import { loadMine, saveMine, useApp, type Mine } from '../state'

const EXAMPLES = ['Navy blue formal shoes for a wedding in Lahore, under 25,000 PKR', 'Cotton kurta for Eid in Karachi, under 8,000 PKR', 'Leather laptop bag for the office, under 12k', "Women's lawn suit for Eid, under 10,000", 'Navy leather oxford shoes in Dubai, up to 300 AED', 'I need a good watch']
const EMPTY = { budget_min: '', budget_max: '', country: '' }
type Key = 'item' | 'gender' | 'season' | 'size' | 'color' | 'style' | 'brand' | 'occasion'
type Picks = Partial<Record<Key, Choice | null>>

export function SearchPage() {
  const { options: o, setSession } = useApp()
  const go = useNavigate()
  const [q, setQ] = useState('')
  const [f, setF] = useState(EMPTY)
  const [pick, setPick] = useState<Picks>({})
  const [mine, setMine] = useState<Mine>(loadMine)
  const [prio, setPrio] = useState<Priority>('balanced')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (k: keyof typeof EMPTY) => (v: string) => setF((x) => ({ ...x, [k]: v }))
  const choose = (k: Key) => (c: Choice | null) => { setErr(''); setPick((x) => ({ ...x, [k]: c })) }
  const own = (k: Key): Choice[] => (mine[k] ?? []).map((label) => ({ value: `own:${label}`, label, custom: true }))
  const add = (k: Key) => (t: string) => {
    const label = k === 'size' ? t.toUpperCase() : t
    const next = { ...mine, [k]: [...new Set([...(mine[k] ?? []), label])].slice(-20) }
    setMine(next)
    saveMine(next)
    choose(k)({ value: `own:${label}`, label, custom: true })
  }

  const cat = o?.categories.find((c) => c.value === pick.item?.value)
  const sizes = cat ? cat.sizes : [...new Set(o?.categories.flatMap((c) => c.sizes))]
  const brands = (o?.brands ?? []).filter((b) => !cat || b.groups.includes(cat.group))
  const pickItem = (c: Choice | null) => {
    const next = o?.categories.find((x) => x.value === c?.value)
    // A shoe size or a shoe brand makes no sense once the item is a watch.
    setPick((x) => ({
      ...x, item: c,
      size: next && x.size && !x.size.custom && !next.sizes.includes(x.size.value) ? null : x.size,
      brand: next && x.brand && !x.brand.custom && !o?.brands.find((b) => b.value === x.brand?.value)?.groups.includes(next.group) ? null : x.brand,
    }))
    setErr('')
  }
  const text = (k: Key) => pick[k]?.label
  const chosen = (['season', 'gender', 'color', 'style', 'brand', 'item', 'size', 'occasion'] as Key[]).filter((k) => pick[k])
  const typed = (k: Key) => (pick[k]?.custom ? pick[k]?.label : undefined)
  const listed = (k: Key) => (pick[k]?.custom ? undefined : pick[k]?.value)

  const start = async () => {
    if (busy) return
    // With no text, the choices themselves are the request.
    const said = q.trim() || [text('season'), text('gender'), text('color'), text('style'), text('brand'), text('item'), pick.size && `size ${text('size')}`, pick.occasion && `for ${text('occasion')}`].filter(Boolean).join(' ')
    if (q.trim().length < 2 && !pick.item) return setErr(chosen.length ? 'Choose an item too, or describe what you need.' : 'Describe what you need, or choose an item below.')
    const min = toNumber(f.budget_min), max = toNumber(f.budget_max)
    if (min != null && max != null && min > max) return setErr('The minimum budget is higher than the maximum.')
    setBusy(true)
    setErr('')
    try {
      const filters = {
        category: listed('item'), custom_item: typed('item'), color: listed('color'), custom_color: typed('color'), style: listed('style'), custom_style: typed('style'),
        season: listed('season'), gender: listed('gender'), occasion: listed('occasion'), size: text('size'), brand: text('brand'),
        country: f.country || undefined, budget_min: min, budget_max: max,
      } as SearchRequest['filters']
      const s = await api<Search>('/search', { json: { query: said.slice(0, 500), filters, priority: prio } })
      setSession(s.session_id)
      void go(`/search/${s.session_id}`)
    } catch (e) { setErr(message(e)); setBusy(false) }
  }

  return <>
    <form onSubmit={(e) => { e.preventDefault(); void start() }}>
    <div className="hero"><div className="wrap">
      <h1>What are you shopping for?</h1>
      <p className="lead">Describe what you need, choose from the filters below, or do both. We check retailer product pages and rank what we find by your needs, the quality evidence and the value.</p>
      <div style={{ maxWidth: 860 }}>
        <label htmlFor="q" className="sr-only">Shopping request</label>
        <div className="sbox">
          <textarea id="q" rows={2} maxLength={500} value={q} placeholder="e.g. Navy blue formal shoes for a wedding in Lahore, under 25,000 PKR" onChange={(e) => { setQ(e.target.value); setErr('') }}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void start() } }} />
        </div>
      </div>
      <div className="ex" aria-label="Example requests" role="group">{EXAMPLES.map((e) => <button type="button" key={e} disabled={busy} onClick={() => { setQ(e); setErr('') }}>{e}</button>)}</div>
    </div></div>
    <div className="wrap band filters">
      <div className="fhead"><h2>Choose your filters</h2><p className="mut">All optional. Pick one in each row. A filter wins over what you typed above.</p></div>
      {!o ? <p className="mut">Loading filters…</p> : <>
        <FilterGroup id="g-item" label="Item" options={[...o.categories, ...own('item')]} value={pick.item ?? null} onChange={pickItem} onAdd={(t) => add('item')(t)} maxLength={40} placeholder="e.g. Belt" />
        <div className="fpair">
          <FilterGroup id="g-season" label="Season" options={o.seasons} value={pick.season ?? null} onChange={choose('season')} />
          <FilterGroup id="g-for" label="For" options={GENDERS} value={pick.gender ?? null} onChange={choose('gender')} />
        </div>
        <FilterGroup id="g-size" label={cat?.group === 'shoe' ? 'Shoe size (EU)' : 'Size'} options={[...sizes.map((v) => ({ value: v, label: v })), ...own('size')]} value={pick.size ?? null} onChange={choose('size')} onAdd={add('size')} maxLength={10} placeholder="e.g. 47" />
        <FilterGroup id="g-color" label="Color" options={[...o.colors, ...own('color')]} value={pick.color ?? null} onChange={choose('color')} onAdd={add('color')} swatch={(v) => HEX[v]} placeholder="e.g. Teal" />
        <FilterGroup id="g-style" label="Style" options={[...o.styles, ...own('style')]} value={pick.style ?? null} onChange={choose('style')} onAdd={add('style')} placeholder="e.g. Vintage" />
        <FilterGroup id="g-brand" label="Brand" options={[...brands, ...own('brand')]} value={pick.brand ?? null} onChange={choose('brand')} onAdd={add('brand')} maxLength={80} limit={14} placeholder="e.g. Ecco" />
        <FilterGroup id="g-occ" label="Occasion" options={o.occasions} value={pick.occasion ?? null} onChange={choose('occasion')} />
        <div className="fgrid">
          <Input id="f-min" label="Budget min" type="number" min="0" placeholder="Any" value={f.budget_min} onValue={set('budget_min')} />
          <Input id="f-max" label="Budget max" type="number" min="1" placeholder="Any" value={f.budget_max} onValue={set('budget_max')} />
          <Select id="f-country" label="Country" any="From my text" value={f.country} options={o.countries.map((c) => ({ value: String(c.code), label: `${c.name} (${c.currency})` }))} onChange={set('country')} />
          <Select id="f-prio" label="Priority" value={prio} options={PRIORITIES.map(([value, label]) => ({ value, label }))} onChange={(v) => setPrio(v as Priority)} />
        </div>
      </>}
      <div className="go">
        <div><b>{chosen.length ? 'Your choices' : 'No filters chosen'}</b>
          {chosen.length > 0 && <div className="chips">{chosen.map((k) => <button type="button" className="chip" key={k} aria-label={`Remove ${text(k)}`} onClick={() => (k === 'item' ? pickItem : choose(k))(null)}>{text(k)} <span aria-hidden="true">×</span></button>)}
            <button type="button" className="btn link" onClick={() => setPick({})}>Clear all</button></div>}
          {err && <p className="err" role="alert">{err}</p>}</div>
        <button className="btn pri" type="submit" disabled={busy}>{busy ? 'Starting…' : 'Search'}</button>
      </div>
    </div>
    </form>
    <div className="wrap band"><div className="trust">
      <div><h3>Every fact has a source</h3><p className="mut">Price, stock, material and ratings link back to the retailer page, with the time we checked.</p></div>
      <div><h3>Missing stays unknown</h3><p className="mut">If a page doesn't state the material or stock, we say so. We never fill the gap with a guess.</p></div>
      <div><h3>Reasons for and against</h3><p className="mut">Each card says why the product fits your request and why it might not.</p></div>
      <div><h3>You buy from the retailer</h3><p className="mut">We don't take payment. Sponsored items are labelled and never change the ranking.</p></div>
    </div>{o && <p className="covl"><b>Where we search:</b> {o.markets.join(' and ')}. <b>Categories:</b> {o.categories.map((c) => c.label.toLowerCase()).join(', ')}.</p>}</div>
  </>
}
