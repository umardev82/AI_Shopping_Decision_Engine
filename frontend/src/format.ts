import type { Intent, Offer, Options, Priority } from './api'

export const num = (n: number | string, digits = 2) => Number(n).toLocaleString('en-US', { maximumFractionDigits: digits })
export const money = (amount: number | string | null | undefined, currency: string | null | undefined) =>
  amount == null || !currency ? 'Price not found' : `${currency} ${num(amount)}`
export const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
export function when(iso: string): string {
  const d = new Date(iso)
  return d.toDateString() === new Date().toDateString() ? time(iso) : `${d.toLocaleDateString([], { day: 'numeric', month: 'short' })}, ${time(iso)}`
}
export function ago(iso: string, now = Date.now()): string {
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000))
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`
}
export const pct = (v: number | null | undefined) => (v == null ? 'No data' : `${Math.round(v * 100)}%`)
export const label = (list: { value: string; label: string }[] | undefined, v: string | null | undefined) =>
  list?.find((o) => o.value === v)?.label ?? v ?? ''

/** Only http(s) links may be opened, whatever a retailer page said. */
export const safeUrl = (u: string | null | undefined) => (u && /^https?:\/\//i.test(u) ? u : undefined)

export const availability: Record<Offer['availability_status'], string> = {
  in_stock: 'Available per retailer website', preorder: 'Pre-order per retailer website',
  out_of_stock: 'Out of stock per retailer website', unknown: 'Stock not stated on the page',
}

export function budgetText(b: Intent['budget']): string | null {
  if (!b) return null
  const c = b.currency ?? 'PKR'
  if (b.min != null && b.max != null) return `${money(b.min, c)} to ${num(b.max)}`
  if (b.max != null) return `Up to ${money(b.max, c)}`
  return b.min != null ? `From ${money(b.min, c)}` : null
}

export function intentChips(it: Intent, o: Options | undefined): [string, string][] {
  const from = (k: string) => ({ profile: ' (from profile)', assumed: ' (assumed)' })[it.detected?.[k] ?? ''] ?? ''
  const c: [string, string | null | undefined][] = [
    ['Category', it.category ? label(o?.categories, it.category) : it.item ?? 'Not clear yet'],
    ['Season', it.season && label(o?.seasons, it.season)],
    ['Color', it.color && label(o?.colors, it.color)], ['Budget', budgetText(it.budget)],
    ['Occasion', it.occasion && label(o?.occasions, it.occasion)], ['Style', it.style && label(o?.styles, it.style)],
    ['For', it.gender && (it.gender === 'men' ? 'Men' : 'Women')],
    ['Size', it.size && `${it.size}${from('size')}${it.size_required === false ? ' (nice to have)' : ''}`],
    ['Brand', it.brand], ['Also', it.keywords?.join(', ')], ['City', it.city],
    ['Country', `${it.country === 'AE' ? 'UAE' : 'Pakistan'}${from('country')}`],
    ['Match', it.match_mode === 'exact' ? 'Exact product' : 'Similar is fine'],
  ]
  return c.filter((x): x is [string, string] => Boolean(x[1]))
}

export const toNumber = (v: string) => (v.trim() === '' || Number.isNaN(Number(v)) ? null : Number(v))
export const GENDERS = [{ value: 'men', label: 'Men' }, { value: 'women', label: 'Women' }]
export const PRIORITIES: [Priority, string][] = [['balanced', 'Balanced'], ['quality', 'Best quality'], ['value', 'Best value'], ['match', 'Closest match']]
