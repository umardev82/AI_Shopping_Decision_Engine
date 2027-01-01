import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, api, message, type Intent, type Mode, type Offer, type Priority, type Refine, type Search, type Weights } from '../api'
import { EvidenceDialog } from '../components/EvidenceDialog'
import { Chips, EditIntent } from '../components/Intent'
import { ProductCard, SponsoredCard } from '../components/ProductCard'
import { TryOnDialog } from '../components/TryOnDialog'
import { money, PRIORITIES } from '../format'
import { useApp } from '../state'

const STAGES = ['searching', 'extracting', 'comparing', 'ranking'] as const
const REFINE: Record<Mode, string> = { cheaper: 'Cheaper than', better: 'Better quality evidence than', similar: 'Similar to', match: 'Closer match than', value: 'Better value than' }
const ERRORS: Record<string, string> = {
  not_set_up: 'No search service is set up yet. Add a SerpApi or Tavily key in backend/.env, then restart the app.',
  insufficient_candidates: 'The search services found no product for this request.',
  invalid_api_key: 'A search service refused our API key. Check the keys in backend/.env.',
  rate_limited: 'A search service says its limit is used up. Try again later, or check the plan.',
  connection_failed: 'We could not connect to the search services. Check the internet connection and try again.',
  provider_timeout: 'The search services took too long to answer. Please try again.',
}
const waiting = (s: Search | undefined) => s?.status === 'queued' || s?.status === 'running'

export function ResultsPage() {
  const { id = '' } = useParams()
  return <Results key={id} id={id} />
}

function Results({ id }: { id: string }) {
  const { setSession, toast } = useApp()
  const [s, setS] = useState<Search>()
  const [err, setErr] = useState<ApiError | Error>()
  const [busy, setBusy] = useState(false)
  const [edit, setEdit] = useState(false)
  const [ref, setRef] = useState<Refine>()
  const [evidence, setEvidence] = useState<Offer>()
  const [tryon, setTryon] = useState<Offer>()
  const refBox = useRef<HTMLElement>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    try { setS(await api<Search>(`/search/${id}`, { signal })); setErr(undefined) } catch (e) {
      if (signal?.aborted) return
      setErr(e as Error)
      if (e instanceof ApiError && e.status === 404) setSession(null)
    }
  }, [id, setSession])
  useEffect(() => {
    const c = new AbortController()
    void load(c.signal)
    return () => c.abort()
  }, [load])
  const poll = waiting(s)
  useEffect(() => {
    if (!poll) return
    const c = new AbortController()
    const h = setInterval(() => void load(c.signal), 900)
    return () => { clearInterval(h); c.abort() }
  }, [poll, load])
  useEffect(() => { if (ref) refBox.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }) }, [ref])

  const act = async (f: () => Promise<void>) => {
    if (busy) return
    setBusy(true)
    try { await f() } catch (e) { toast(message(e)) } finally { setBusy(false) }
  }
  const answer = (json: object) => act(async () => { setS(await api<Search>(`/search/${id}/clarify`, { json })); setRef(undefined); setEdit(false); window.scrollTo(0, 0) })
  const rerank = (json: { priority: Priority } | { weights: Weights }) => act(async () => { setS(await api<Search>(`/search/${id}/rerank`, { json })) })
  const refine = (json: { mode?: Mode; text?: string; offer_id?: string }) => act(async () => { setRef(await api<Refine>('/refine', { json: { session_id: id, ...json } })) })

  if (!s) return <div className="wrap band empty"><h2>{err ? 'We could not open this search' : 'Loading…'}</h2>{err && <><p className="mut" style={{ marginTop: 8 }}>{err instanceof ApiError && err.status === 404 ? 'It may have been deleted, or it was made in another browser.' : err.message}</p>
    <div className="ract"><Link className="btn pri" to="/">Start a new search</Link><button className="btn" type="button" onClick={() => void load()}>Try again</button></div></>}</div>

  if (waiting(s)) return <Progress s={s} offline={!!err} />
  if (s.status === 'needs_clarification' && s.clarification) {
    const q = s.clarification
    return <div className="wrap band" style={{ maxWidth: 860 }}>
      <p className="mut sm">Your request</p><h2>{s.query}</h2>
      <h3 style={{ margin: '20px 0 10px' }}>What we understood</h3><Chips intent={s.intent} />
      <div className="q"><p className="big">{q.question}</p><p className="mut sm">{q.hint}</p>
        <div className="opts">{q.options.map((o) => <button className="btn" type="button" key={o.value} disabled={busy} onClick={() => answer({ key: q.key, answer: o.value })}>{o.label}</button>)}
          <button className="btn link" type="button" disabled={busy} onClick={() => answer({ key: q.key, answer: '' })}>Skip</button></div></div>
    </div>
  }

  const actions = { session: id, onEvidence: setEvidence, onTryon: setTryon, onRefine: (mode: Mode, offer_id: string) => void refine({ mode, offer_id }) }
  const cards = s.results.map((c) => <ProductCard key={c.offer.offer_id} card={c} {...actions} />)
  if (s.sponsored && cards.length) cards.splice(Math.min(2, cards.length), 0, <SponsoredCard key="sponsored" offer={s.sponsored} onEvidence={setEvidence} />)
  return <>
    <div className="wrap band rhead">
      <div className="rtop"><div><p className="mut sm">Results for</p><h2>{s.query}</h2></div>
        <div className="ract"><button className="btn" type="button" aria-expanded={edit} onClick={() => setEdit(!edit)}>Edit what we understood</button><Link className="btn" to="/">New search</Link></div></div>
      <Chips intent={s.intent} />
      {edit && <EditIntent intent={s.intent} busy={busy} onCancel={() => setEdit(false)} onApply={(intent) => void answer({ intent })} />}
      {cards.length > 0 && <Tools s={s} busy={busy} rerank={rerank} onRefine={(text) => void refine({ text })} />}
    </div>
    <div className="wrap">
      {s.status === 'failed' ? <div className="empty"><h3>This search did not finish</h3><p className="mut" style={{ marginTop: 8 }}>{ERRORS[s.error_code ?? ''] ?? 'Something went wrong on our side. Please try again.'}</p>
        <div className="ract"><button className="btn pri" type="button" disabled={busy} onClick={() => void answer({ intent: s.intent })}>Try again</button><button className="btn" type="button" onClick={() => setEdit(true)}>Change the request</button></div></div> : <>
        <CoverageRow s={s} />
        {ref && <section className="refb" ref={refBox} aria-label="Refined results"><div className="rt"><div><h3>{REFINE[ref.mode]} {ref.base.title} ({money(ref.base.price_amount, ref.base.currency)})</h3><p className="mut sm">{ref.note}</p></div><button className="btn" type="button" onClick={() => setRef(undefined)}>Close</button></div>
          {ref.results.length ? <div className="grid">{ref.results.map((c) => <ProductCard key={c.offer.offer_id} card={c} {...actions} />)}</div> : <p>We found no such option among the products we checked.</p>}</section>}
        {cards.length ? <div className="grid">{cards}</div> : <Empty s={s} busy={busy} relax={(intent) => void answer({ intent })} onEdit={() => { setEdit(true); window.scrollTo(0, 0) }} />}
        {cards.length > 0 && s.excluded.length > 0 && <details className="exd"><summary>{s.excluded.length} left out by your conditions</summary><Left s={s} /></details>}
      </>}
      {s.progress.length > 0 && <details className="exd"><summary>What we checked</summary><Log s={s} /></details>}
    </div>
    {evidence && <EvidenceDialog session={id} offer={evidence} onClose={() => setEvidence(undefined)} />}
    {tryon && <TryOnDialog offer={tryon} onClose={() => setTryon(undefined)} />}
  </>
}

const Left = ({ s }: { s: Search }) => <ul>{s.excluded.map((e, i) => <li key={i}><b>{e.title}</b> ({e.retailer_name}): {e.reason}</li>)}</ul>
const Log = ({ s }: { s: Search }) => <ol className="plog">{s.progress.map((p, i) => <li key={i} className={p.level}>{p.text}</li>)}</ol>

function Progress({ s, offline }: { s: Search; offline: boolean }) {
  const cur = STAGES.indexOf(s.stage as (typeof STAGES)[number])
  return <div className="wrap band">
    <p className="mut sm">{s.query}</p><h2 role="status">{cur < 0 ? 'Getting ready' : s.stage![0].toUpperCase() + s.stage!.slice(1)}…</h2>
    <div className="stages">{STAGES.map((x, i) => <div key={x} className={`stg${i < cur ? ' done' : i === cur ? ' run' : ''}`}><i />{x[0].toUpperCase() + x.slice(1)}</div>)}</div>
    {offline && <p className="err" role="alert">We lost the connection to the server. Still trying…</p>}
    {s.progress.length > 0 && <Log s={s} />}
  </div>
}

function CoverageRow({ s }: { s: Search }) {
  const c = s.coverage, n = s.results.length
  return <div className="cov">
    <div><h4>Search coverage</h4><p className={`lv ${c.search_level}`}>{c.search_level}</p><p className="mut sm">{c.search_reason}</p></div>
    <div><h4>Recommendation confidence</h4><p className={`lv ${c.recommendation_level}`}>{c.recommendation_level}</p><p className="mut sm">{c.recommendation_reason}</p></div>
    <div><h4>How to read this</h4><p className="sm">{n > 0 ? <><b>#1 is the best of the {n} results below</b>, not of the whole market. </> : 'No result met all your conditions. '}Prices and stock are as shown on retailer sites or their Google listings when we checked.{s.fx_note && ` ${s.fx_note}`}</p></div>
  </div>
}

function Tools({ s, busy, rerank, onRefine }: { s: Search; busy: boolean; rerank: (j: { priority: Priority } | { weights: Weights }) => void; onRefine: (t: string) => void }) {
  const { options, toast } = useApp()
  const [w, setW] = useState(s.weights)
  const [text, setText] = useState('')
  const [seen, setSeen] = useState(s.weights)
  if (seen !== s.weights) { setSeen(s.weights); setW(s.weights) }
  const active = PRIORITIES.find(([k]) => { const p = options?.presets[k]; return p && p.match === s.weights.match && p.quality === s.weights.quality && p.value === s.weights.value })?.[0]
  const vals = { match: w.match ?? 0, quality: w.quality ?? 0, value: w.value ?? 0 }, total = vals.match + vals.quality + vals.value
  const commit = () => { if (!total) toast('At least one weight must be above zero'); else if (vals.match !== s.weights.match || vals.quality !== s.weights.quality || vals.value !== s.weights.value) rerank({ weights: vals }) }
  return <div className="tools">
    <fieldset style={{ border: 0, padding: 0, margin: 0 }}><legend className="lbl">Priority</legend><div className="seg">{PRIORITIES.map(([k, l]) => <span key={k}><input type="radio" name="prio" id={`p-${k}`} checked={active === k} disabled={busy} onChange={() => rerank({ priority: k })} /><label htmlFor={`p-${k}`}>{l}</label></span>)}</div></fieldset>
    <details className="wts"><summary>Ranking weights</summary>{([['match', 'Personal match'], ['quality', 'Quality evidence'], ['value', 'Value']] as const).map(([k, l]) => <div className="wr" key={k}><label htmlFor={`w-${k}`}>{l}</label>
      <input id={`w-${k}`} type="range" min="0" max="100" value={vals[k]} onChange={(e) => setW({ ...vals, [k]: Number(e.target.value) })} onPointerUp={commit} onKeyUp={commit} onBlur={commit} /><b>{total ? Math.round(vals[k] / total * 100) : 0}%</b></div>)}</details>
    <form className="rf" onSubmit={(e) => { e.preventDefault(); if (text.trim()) onRefine(text.trim()) }}><div style={{ flex: 1 }}><label htmlFor="rfq" className="lbl">Refine the top result</label><input id="rfq" className="inp" maxLength={200} value={text} placeholder="e.g. something cheaper, better quality, similar" onChange={(e) => setText(e.target.value)} /></div><button className="btn" type="submit" disabled={busy} style={{ alignSelf: 'flex-end' }}>Refine</button></form>
  </div>
}

function Empty({ s, busy, relax, onEdit }: { s: Search; busy: boolean; relax: (i: Intent) => void; onEdit: () => void }) {
  const n = s.excluded.length
  return <div className="empty"><h3>{n ? 'No product met all your conditions' : 'We found no products for this request'}</h3>
    {n > 0 && <><p className="mut" style={{ marginTop: 8 }}>We checked {n} product{n > 1 ? 's' : ''}, and each one missed a condition:</p><Left s={s} /></>}
    <div className="ract">{s.relaxations.map((r, i) => <button className={`btn${i ? '' : ' pri'}`} type="button" key={r.label} disabled={busy} onClick={() => relax(r.intent)}>{r.label}</button>)}<button className="btn" type="button" onClick={onEdit}>Edit the request</button></div></div>
}
