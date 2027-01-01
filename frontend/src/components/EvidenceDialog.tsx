import { useEffect, useState } from 'react'
import { api, message, track, type Card, type Evidence, type Offer } from '../api'
import { safeUrl, when } from '../format'
import { Dialog } from './Dialog'

const SOURCE: Record<string, string> = { jsonld: 'Product data in the page', og: 'Page preview data', dom: 'Visible page text', provider: 'Extraction service', shopping: 'Google listing', llm: 'Read by AI from page text' }
const FIELD: Record<string, string> = { sizes: 'Sizes', price: 'Price', title: 'Title', rating: 'Rating', material: 'Material', color: 'Color', availability: 'Stock' }
const name = (f: string) => FIELD[f] ?? (f[0].toUpperCase() + f.slice(1)).replaceAll('_', ' ')
/** Turns stored values such as in_stock or ["wedding"] into plain words. */
function pretty(field: string, v: string | null): string {
  if (v == null) return 'Unknown'
  if (field === 'rating' && Number(v) <= 1) return `${Math.round(Number(v) * 100)} out of 100`
  try {
    const x: unknown = JSON.parse(v)
    if (Array.isArray(x)) return x.join(', ')
    if (x && typeof x === 'object') return Object.entries(x).map(([k, y]) => `${k}: ${Array.isArray(y) ? y.join(', ') || 'none' : String(y)}`).join('; ').replaceAll('_', ' ')
  } catch { /* plain text */ }
  return v.replaceAll('_', ' ')
}
const short = (s: string) => (s.length > 160 ? `${s.slice(0, 160)}…` : s)

function Parts({ title, score, parts }: { title: string; score: number | null; parts: Card['match_parts'] }) {
  return <div className="scroll"><table><thead><tr><th>{title}: {score ?? 'not scored'}</th><th>Weight</th><th>Score</th></tr></thead>
    <tbody>{parts.map((p) => <tr key={p.label}><td>{p.label}</td><td>{p.weight}</td><td>{p.score}</td></tr>)}</tbody></table></div>
}

export function EvidenceDialog({ session, offer, onClose }: { session: string; offer: Offer; onClose: () => void }) {
  const [d, setD] = useState<Evidence>()
  const [err, setErr] = useState('')
  useEffect(() => {
    let on = true
    track('evidence_opened', offer.offer_id)
    api<Evidence>(`/search/${session}/evidence/${offer.offer_id}`).then((x) => on && setD(x), (e) => on && setErr(message(e)))
    return () => { on = false }
  }, [session, offer.offer_id])
  const c = d?.card, url = safeUrl(offer.canonical_url)
  return (
    <Dialog title={`Evidence: ${offer.title}`} onClose={onClose}>
      <p className="sm" style={{ overflowWrap: 'anywhere' }}><b>Source page:</b> {offer.is_demo || !url ? `${offer.canonical_url} (demo retailer)` : <a href={url} target="_blank" rel="noopener noreferrer">{url}</a>}<br /><b>Checked:</b> {when(offer.availability_checked_at)}</p>
      {err && <p className="err" role="alert">{err}</p>}
      {!d && !err && <p className="mut" style={{ marginTop: 16 }}>Loading evidence…</p>}
      {d && <>
        <h4>{d.evidence.some((e) => e.source_type === 'shopping') ? 'What its Google listing says (we could not read the shop\'s own page)' : 'What the page says'}</h4>
        <div className="scroll"><table><thead><tr><th>Field</th><th>As written</th><th>We read it as</th><th>Source</th><th>Confidence</th></tr></thead><tbody>
          {d.evidence.map((e) => <tr key={e.field}><td>{name(e.field)}</td><td>{short(e.raw_value)}</td><td>{short(pretty(e.field, e.normalized_value))}</td><td><span className="src">{SOURCE[e.source_type]}</span></td><td>{Math.round(e.confidence * 100)}%</td></tr>)}
          {d.missing_fields.map((f) => <tr key={f}><td>{name(f)}</td><td colSpan={4}><span className="nf">Not found</span></td></tr>)}
        </tbody></table></div>
        {c && <>
          <h4>Why this</h4><ul>{c.why.map((r) => <li key={r.text}>{r.text}</li>)}{!c.why.length && <li>None found</li>}</ul>
          <h4>Why not</h4><ul>{c.why_not.map((r) => <li key={r.text}>{r.text}</li>)}{!c.why_not.length && <li>None found</li>}</ul>
          <h4>How it was scored</h4>
          <div className="two"><Parts title="Personal match" score={c.match_score} parts={c.match_parts} /><Parts title="Quality evidence" score={c.quality_score} parts={c.quality_parts} /></div>
          <p className="sm" style={{ marginTop: 10 }}>Missing facts are left out of a score and lower the confidence instead (here: <b>{c.confidence}</b>). Value compares the price with the quality evidence across these results.</p>
        </>}
      </>}
    </Dialog>
  )
}
