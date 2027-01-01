import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, message, type Card, type Compare } from '../api'
import { ProductImage } from '../components/Art'
import { VisitButton } from '../components/ProductCard'
import { money, time } from '../format'
import { useApp } from '../state'

const STOCK = { in_stock: 'In stock', preorder: 'Pre-order', out_of_stock: 'Out of stock', unknown: '' }
const NF = <span className="nf">Not found</span>

export function ComparePage() {
  const { compare, session, toggleCompare } = useApp()
  const [d, setD] = useState<Compare>()
  const [err, setErr] = useState('')
  useEffect(() => {
    if (!compare || compare.ids.length < 2) return
    const c = new AbortController()
    api<Compare>('/compare', { json: { session_id: compare.session, offer_ids: compare.ids }, signal: c.signal })
      .then((x) => { setD(x); setErr('') }, (e) => { if (!c.signal.aborted) setErr(message(e)) })
    return () => c.abort()
  }, [compare])
  const n = compare?.ids.length ?? 0
  const items = d?.items.filter((i) => compare?.ids.includes(i.offer.offer_id)) ?? []
  const row = (name: string, f: (c: Card) => ReactNode, best?: string) => <tr key={name || 'visit'}><th className="name" scope="row">{name}</th>{items.map((c) => {
    const win = best && d?.best[best]?.includes(c.offer.offer_id)
    return <td key={c.offer.offer_id} className={win ? 'best' : ''}>{f(c)}{win && <span className="sr-only"> (strongest)</span>}</td>
  })}</tr>
  return <div className="wrap band">
    <h2>Compare</h2><p className="mut" style={{ margin: '6px 0 20px' }}>Two to five products side by side. The strongest value in a row is highlighted.</p>
    {n < 2 ? <div className="empty"><p>{n ? 'Choose at least one more product' : 'Choose 2 to 5 products'} with the Compare checkbox on result cards.</p><div className="ract"><Link className="btn pri" to={session ? `/search/${session}` : '/'}>{session ? 'Go to results' : 'Start a search'}</Link></div></div>
      : err ? <p className="err" role="alert">{err}</p> : items.length < 2 ? <p className="mut">Loading…</p>
      : <div className="scroll"><table className="ctab"><thead><tr><th className="name">Product</th>{items.map(({ offer: o }) => <th key={o.offer_id}><div className="pic"><ProductImage offer={o} /></div><span style={{ display: 'block', marginTop: 8, color: 'var(--ink)', fontSize: 14 }}>{o.title}</span>
        <button className="btn link" type="button" aria-label={`Remove ${o.title}`} onClick={() => toggleCompare(compare!.session, o.offer_id, false)}>Remove</button></th>)}</tr></thead><tbody>
        {row('Price', (c) => <>{money(c.offer.price_amount, c.offer.currency)}{c.offer.currency !== c.converted_currency && <><br /><span className="mut sm">≈ {money(c.price_converted, c.converted_currency)}</span></>}</>, 'price')}
        {row('Retailer', (c) => c.offer.retailer_name)}
        {row('Stock', (c) => c.offer.availability_status === 'unknown' ? NF : <>{STOCK[c.offer.availability_status]}<br /><span className="mut sm">checked {time(c.offer.availability_checked_at)}</span></>)}
        {row('Material', (c) => c.offer.material ?? NF)}
        {row('Color', (c) => c.offer.color ?? NF)}
        {row('Sizes', (c) => c.offer.size_options?.join(', ') ?? NF)}
        {row('Rating', (c) => c.offer.rating_value != null ? `${c.offer.rating_value}/${c.offer.rating_scale ?? 5}${c.offer.review_count != null ? ` (${c.offer.review_count} reviews)` : ''}` : NF)}
        {row('Review highlights', (c) => c.offer.positive_signals.join('; ') || NF)}
        {row('Complaints', (c) => c.offer.complaints.join('; ') || NF)}
        {row('Personal match', (c) => c.match_score, 'match')}
        {row('Quality evidence', (c) => c.quality_score ?? 'Not enough reliable information', 'quality')}
        {row('Value', (c) => c.value_score ?? '', 'value')}
        {row('Overall', (c) => c.total_score, 'total')}
        {row('Confidence', (c) => <><b>{c.confidence}</b><br /><span className="mut sm">{c.confidence_reason}</span></>)}
        {row('', (c) => <VisitButton offer={c.offer} primary />)}
      </tbody></table></div>}
  </div>
}
