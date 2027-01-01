import { track, type Card, type Mode, type Offer } from '../api'
import { ago, availability, money, safeUrl, time } from '../format'
import { useApp } from '../state'
import { ProductImage } from './Art'

const LABEL: Record<string, string> = { 'Best Match': 'bm', 'Best Value': 'bv', 'Best Budget': 'bb', Alternative: 'al' }
export type Actions = { session: string; onEvidence: (o: Offer) => void; onTryon: (o: Offer) => void; onRefine?: (m: Mode, id: string) => void }

export function Availability({ offer: o }: { offer: Offer }) {
  const s = o.availability_status
  return <p className={`av ${s === 'out_of_stock' ? 'no' : s === 'in_stock' && !o.is_stale ? '' : 'unk'}`}>
    <span>{o.from_google ? availability[s].replace('retailer website', 'Google listing') : availability[s]} · checked {time(o.availability_checked_at)} ({ago(o.availability_checked_at)}){o.is_stale && ' · may be outdated'}</span></p>
}

export function VisitButton({ offer: o, primary }: { offer: Offer; primary?: boolean }) {
  const { toast } = useApp()
  const cls = `btn${primary ? ' pri' : ''}`
  if (o.is_demo) return <button className={cls} type="button" onClick={() => toast('This is a demo retailer, so there is no real page to open')}>Visit retailer</button>
  const url = safeUrl(o.canonical_url)
  return url ? <a className={cls} href={url} target="_blank" rel={`noopener noreferrer${o.sponsored ? ' sponsored' : ''}`} onClick={() => track('product_click', o.offer_id)}>Visit retailer</a> : null
}

function Score({ name, v }: { name: string; v: number | null }) {
  return <div className="sr"><span>{name}</span>{v == null ? <span className="nei">Not enough reliable information</span>
    : <><span className="bar"><i style={{ width: `${v}%` }} /></span><b>{v}</b></>}</div>
}

export function ProductCard({ card: c, session, onEvidence, onTryon, onRefine }: { card: Card } & Actions) {
  const { compare, toggleCompare } = useApp()
  const o = c.offer
  return (
    <article className="card" aria-label={o.title}>
      <div className="pic"><ProductImage offer={o} />
        <div className="badges">{c.labels.map((l) => <span className={`lab ${LABEL[l] ?? ''}`} key={l}>{l}</span>)}</div>
        {c.rank != null && <span className="rank">#{c.rank}<small>score {c.total_score}</small></span>}</div>
      <div className="cb">
        <p className="ret"><b>{o.retailer_name}</b> · {o.retailer_domain}</p>
        <h3>{o.title}</h3>
        <div className="price"><b>{money(o.price_amount, o.currency)}</b>{o.currency !== c.converted_currency && <span className="mut sm">≈ {money(c.price_converted, c.converted_currency)}</span>}</div>
        <Availability offer={o} />
        {c.summary && <p className="sum">{c.summary}</p>}
        <div className="scores"><Score name="Personal match" v={c.match_score} /><Score name="Quality evidence" v={c.quality_score} /><Score name="Value" v={c.value_score} /></div>
        <p className="conf">Confidence: <b className={c.confidence}>{c.confidence}</b> · {c.confidence_reason}</p>
        <div className="why">
          <div><h4>Why this</h4><ul>{c.why.slice(0, 3).map((r) => <li key={r.text}>{r.text}</li>)}{!c.why.length && <li className="mut">No strong positive evidence found</li>}</ul></div>
          <div className="n"><h4>Why not</h4><ul>{c.why_not.slice(0, 3).map((r) => <li key={r.text}>{r.text}</li>)}{!c.why_not.length && <li className="mut">No drawbacks found in the evidence</li>}</ul></div>
        </div>
        {c.trade_off && <p className="trd">{c.trade_off}</p>}
        {!!c.other_offers?.length && <p className="sm">Also at {c.other_offers.map((x) => `${x.retailer_name} (${money(x.price_amount, x.currency)})`).join(', ')}</p>}
        <div className="acts">
          <label className="chk"><input type="checkbox" checked={compare?.session === session && compare.ids.includes(o.offer_id)} onChange={(e) => toggleCompare(session, o.offer_id, e.target.checked)} /> Compare</label>
          <button className="btn" type="button" onClick={() => onEvidence(o)}>Evidence</button>
          {o.tryon_supported && <button className="btn" type="button" onClick={() => onTryon(o)}>Try on</button>}
          <VisitButton offer={o} primary />
        </div>
        {onRefine && <div className="refs">Find: {([['cheaper', 'Cheaper'], ['better', 'Better quality'], ['similar', 'Similar']] as [Mode, string][]).map(([m, l]) =>
          <button className="btn" type="button" key={m} onClick={() => onRefine(m, o.offer_id)}>{l}</button>)}</div>}
      </div>
    </article>
  )
}

export function SponsoredCard({ offer: o, onEvidence }: { offer: Offer; onEvidence: (o: Offer) => void }) {
  return (
    <article className="card spon" aria-label={`Sponsored: ${o.title}`}>
      <div className="pic"><ProductImage offer={o} /><div className="badges"><span className="lab sp">Sponsored</span></div></div>
      <div className="cb">
        <p className="ret"><b>{o.retailer_name}</b> · {o.retailer_domain}</p><h3>{o.title}</h3>
        <div className="price"><b>{money(o.price_amount, o.currency)}</b></div><Availability offer={o} />
        <p className="note">Paid placement. It has no score and does not change the ranking of the other results.</p>
        <div className="acts"><button className="btn" type="button" onClick={() => onEvidence(o)}>Evidence</button><VisitButton offer={o} /></div>
      </div>
    </article>
  )
}
