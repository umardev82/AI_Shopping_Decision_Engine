import type { components } from './schema'

type S = components['schemas']
export type Search = S['SearchResponse']
export type Intent = S['Intent']
export type Card = S['ResultCard']
export type Offer = S['OfferOut']
export type Weights = S['Weights']
export type Options = S['OptionsResponse']
export type Profile = S['ProfileResponse']
export type Preferences = S['Preferences']
export type Evidence = S['EvidenceResponse']
export type Compare = S['CompareResponse']
export type Refine = S['RefineResponse']
export type Mode = Refine['mode']
export type Tryon = S['TryonResponse']
export type Metrics = S['Metrics']
export type AdminConfig = S['AdminConfig']
export type RuntimeConfig = AdminConfig['config']
export type Retailer = S['RetailerOut']
export type SearchRequest = S['SearchRequest']
export type Priority = NonNullable<SearchRequest['priority']>

export class ApiError extends Error {
  code: string
  status: number
  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

type Init = { method?: string; json?: unknown; body?: BodyInit; admin?: string; signal?: AbortSignal }

export async function api<T>(path: string, { method, json, body, admin, signal }: Init = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (json !== undefined) headers['Content-Type'] = 'application/json'
  if (admin) headers['X-Admin-Token'] = admin
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method: method ?? (json !== undefined || body ? 'POST' : 'GET'),
      headers, body: json !== undefined ? JSON.stringify(json) : body, credentials: 'same-origin', signal,
    })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ApiError('offline', 'We could not reach the server. Check that it is running, then try again.', 0)
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(data?.error?.code ?? 'internal_error', data?.error?.message ?? 'The server is not responding properly. Please try again.', res.status)
  return data as T
}

export const track = (name: S['EventIn']['name'], offer_id?: string) => void api('/events', { json: { name, offer_id } }).catch(() => undefined)
export const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong. Please try again.')
