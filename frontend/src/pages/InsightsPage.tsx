import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, api, message, type AdminConfig, type Metrics, type Retailer, type RuntimeConfig } from '../api'
import { Input, Select } from '../components/Fields'
import { num, pct, when } from '../format'
import { useApp } from '../state'

type Data = { m: Metrics; c: AdminConfig; r: Retailer[] }
const TABS = [['metrics', 'Metrics'], ['retailers', 'Retailers'], ['config', 'Settings']] as const
const SRC: Record<string, string> = { jsonld: 'Product data', og: 'Page preview data', dom: 'Visible page text', provider: 'Extraction service', shopping: 'Google listing', llm: 'AI text reading' }

export function InsightsPage() {
  const [token, setToken] = useState(() => sessionStorage.getItem('admin') ?? '')
  const [d, setD] = useState<Data>()
  const [err, setErr] = useState('')
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('metrics')
  const load = useCallback(async (t: string) => {
    try {
      const [m, c, r] = await Promise.all([api<Metrics>('/admin/metrics', { admin: t }), api<AdminConfig>('/admin/config', { admin: t }), api<Retailer[]>('/admin/retailers', { admin: t })])
      setD({ m, c, r })
      setErr('')
      sessionStorage.setItem('admin', t)
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 403 ? 'That admin token is not correct.' : message(e))
      if (e instanceof ApiError && e.status === 403) sessionStorage.removeItem('admin')
    }
  }, [])
  // Only a token saved earlier in this tab signs in on its own.
  useEffect(() => { const t = sessionStorage.getItem('admin'); if (t) void load(t) }, [load])
  if (!d) return <div className="wrap band"><h2>Team dashboard</h2><form className="gate sect" onSubmit={(e) => { e.preventDefault(); void load(token) }}>
    <Input id="token" label="Admin token" type="password" autoComplete="off" required value={token} onValue={setToken} /><p className="mut sm" style={{ margin: '6px 0 12px' }}>It is the ADMIN_TOKEN value in backend/.env.</p>
    {err && <p className="err" role="alert" style={{ marginBottom: 10 }}>{err}</p>}<button className="btn pri" type="submit">Open dashboard</button></form></div>
  return <div className="wrap band"><div className="rtop"><h2>Team dashboard</h2><button className="btn" type="button" onClick={() => void load(token)}>Refresh</button></div>
    {err && <p className="err" role="alert">{err}</p>}
    <div className="tabs" role="tablist">{TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>)}</div>
    {tab === 'metrics' ? <MetricsTab m={d.m} /> : tab === 'retailers' ? <RetailersTab rows={d.r} token={token} reload={() => load(token)} /> : <ConfigTab c={d.c} token={token} reload={() => load(token)} />}
  </div>
}

function MetricsTab({ m }: { m: Metrics }) {
  const k: [string, string][] = [[num(m.searches), 'Searches'], [pct(m.search_success_rate), 'Searches with results'], [pct(m.zero_result_rate), 'Zero-result rate'], [m.median_search_seconds == null ? 'No data' : `${m.median_search_seconds} s`, 'Median search time'],
    [pct(m.extraction_success_rate), 'Pages read successfully'], [pct(m.extraction_completeness), 'Key fields found'], [pct(m.click_through_rate), 'Visitors who clicked a product'], [pct(m.repeat_user_rate), 'Visitors on 2+ days'],
    [num(m.compare_uses), 'Compares'], [num(m.refine_uses), 'Refines'], [num(m.tryon_requests), 'Try-ons'], [pct(m.cache_hit_rate), 'Pages from cache'], [num(m.provider_calls), 'Paid search calls'], [num(m.llm_input_tokens), 'AI input tokens'], [num(m.llm_output_tokens), 'AI output tokens']]
  const total = Object.values(m.evidence_sources).reduce((a, b) => a + b, 0)
  return <><h3>Last {m.days} days</h3><div className="kpis" style={{ margin: '12px 0 30px' }}>{k.map(([v, l]) => <div key={l}><b>{v}</b><span>{l}</span></div>)}</div>
    <div style={{ maxWidth: 640 }}><h3>Where facts came from</h3>{total ? Object.entries(m.evidence_sources).sort((a, b) => b[1] - a[1]).map(([s, n]) => <div className="hb" key={s}><span>{SRC[s] ?? s}</span><span className="bar"><i style={{ width: `${n / total * 100}%` }} /></span><b>{Math.round(n / total * 100)}%</b></div>) : <p className="mut">No data yet.</p>}</div>
    <h3 style={{ margin: '30px 0 8px' }}>Latest events</h3><div className="scroll"><table><thead><tr><th>Time</th><th>Event</th><th>Details</th></tr></thead><tbody>{m.recent_events.map((e, i) => <tr key={i}><td>{when(String(e.at))}</td><td>{String(e.name).replaceAll('_', ' ')}</td><td><code style={{ overflowWrap: 'anywhere' }}>{JSON.stringify(e.payload)}</code></td></tr>)}</tbody></table></div></>
}

function RetailersTab({ rows, token, reload }: { rows: Retailer[]; token: string; reload: () => Promise<void> }) {
  const { toast } = useApp()
  const [n, setN] = useState({ name: '', domain: '', country: 'PK' })
  const run = async (f: () => Promise<unknown>, t: string) => { try { await f(); await reload(); toast(t) } catch (e) { toast(message(e)) } }
  const set = (r: Retailer, policy_status: string) => run(() => api(`/admin/retailers/${r.id}`, { method: 'PATCH', json: { policy_status }, admin: token }), `${r.name}: ${policy_status}`)
  return <><p className="note">Approve a retailer only after reading its terms and confirming that automated access is allowed. Approving starts a slow product index. Blocking stops all requests to it.</p>
    <div className="scroll" style={{ marginTop: 14 }}><table><thead><tr><th>Retailer</th><th>Country</th><th>Status</th><th>Indexed</th><th>Action</th></tr></thead><tbody>{rows.map((r) => <tr key={r.id}><td><b>{r.name}</b><br /><span className="mut">{r.domain}{r.is_demo && ' · demo'}</span></td><td>{r.country}</td><td>{r.policy_status}</td>
      <td>{r.is_demo ? 'Not needed' : `${num(r.indexed_items)} products`}{r.last_indexed_at && <><br /><span className="mut">{when(r.last_indexed_at)}</span></>}{r.last_error && <><br /><span className="err">{r.last_error}</span></>}</td>
      <td>{!r.is_demo && <div className="ract">{r.policy_status !== 'approved' && <button className="btn" type="button" onClick={() => set(r, 'approved')}>Approve</button>}{r.policy_status !== 'blocked' && <button className="btn" type="button" onClick={() => set(r, 'blocked')}>Block</button>}</div>}</td></tr>)}</tbody></table></div>
    <form className="sect" style={{ maxWidth: 640 }} onSubmit={(e: FormEvent) => { e.preventDefault(); void run(async () => { await api('/admin/retailers', { json: n, admin: token }); setN({ name: '', domain: '', country: 'PK' }) }, 'Added for review') }}><h3>Add a Shopify retailer</h3><div className="fgrid">
      <Input id="r-name" label="Name" required minLength={2} value={n.name} onValue={(name) => setN({ ...n, name })} /><Input id="r-dom" label="Domain" required placeholder="shop.example.com" value={n.domain} onValue={(v) => setN({ ...n, domain: v.trim().toLowerCase() })} />
      <Select id="r-c" label="Country" value={n.country} options={[{ value: 'PK', label: 'Pakistan' }, { value: 'AE', label: 'UAE' }]} onChange={(country) => setN({ ...n, country })} /></div><button className="btn" type="submit" style={{ marginTop: 12 }}>Add for review</button></form></>
}

function ConfigTab({ c, token, reload }: { c: AdminConfig; token: string; reload: () => Promise<void> }) {
  const { toast } = useApp()
  const [v, setV] = useState<RuntimeConfig>(c.config)
  const F = [['tryon_daily_limit', 'Try-ons per visitor per day', 0, 50], ['stale_after_min', 'Price is old after (minutes)', 5, 10080], ['offer_ttl_min', 'Re-check a page after (minutes)', 1, 1440], ['search_ttl_min', 'Keep paid search results (minutes)', 1, 10080], ['max_extract', 'Pages to read per search', 3, 40], ['max_per_retailer', 'Pages per retailer', 1, 20]] as const
  const W = [['match', 'Personal match'], ['quality', 'Quality evidence'], ['value', 'Value']] as const
  const save = async (e: FormEvent) => { e.preventDefault(); try { await api('/admin/config', { method: 'PUT', json: v, admin: token }); await reload(); toast('Settings saved') } catch (x) { toast(message(x)) } }
  return <><form onSubmit={save}><h3>Limits and freshness</h3><div className="fgrid" style={{ marginTop: 10 }}>{F.map(([k, l, min, max]) => <Input key={k} id={`c-${k}`} label={l} type="number" required min={min} max={max} value={v[k]} onValue={(x) => setV({ ...v, [k]: x === '' ? '' : Number(x) } as RuntimeConfig)} />)}</div>
    <h3 style={{ marginTop: 26 }}>Default ranking weights</h3><div className="fgrid" style={{ marginTop: 10 }}>{W.map(([k, l]) => <Input key={k} id={`c-w-${k}`} label={l} type="number" required min={0} max={100} value={v.default_weights?.[k]} onValue={(x) => setV({ ...v, default_weights: { ...v.default_weights, [k]: x === '' ? '' : Number(x) } } as RuntimeConfig)} />)}</div>
    <button className="btn pri" type="submit" style={{ marginTop: 14 }}>Save settings</button></form>
    <div className="two" style={{ marginTop: 34 }}><div><h3>Services</h3><table><tbody>{Object.entries(c.providers).map(([k, on]) => <tr key={k}><td>{k.replaceAll('_', ' ')}</td><td>{on ? 'On' : 'Not set up'}</td></tr>)}</tbody></table></div>
      <div><h3>Models</h3><table><tbody>{Object.entries(c.models).map(([k, m]) => <tr key={k}><td>{k.replaceAll('_', ' ')}</td><td><code>{m}</code></td></tr>)}</tbody></table></div></div></>
}
