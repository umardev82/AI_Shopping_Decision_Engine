import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, api, type Intent } from './api'
import { ago, budgetText, intentChips, money, safeUrl } from './format'

afterEach(() => vi.unstubAllGlobals())

test('money never invents a price', () => {
  expect(money('18500.00', 'PKR')).toBe('PKR 18,500')
  expect(money('289.50', 'AED')).toBe('AED 289.5')
  expect(money(null, 'PKR')).toBe('Price not found')
  expect(money('10', null)).toBe('Price not found')
})
test('only web links can be opened', () => {
  expect(safeUrl('https://a.pk/x')).toBe('https://a.pk/x')
  for (const bad of ['javascript:alert(1)', ' javascript:alert(1)', 'data:text/html,x', '//a.pk', null]) expect(safeUrl(bad)).toBeUndefined()
})
test('ages', () => {
  const now = Date.parse('2026-12-31T12:00:00Z')
  expect(ago('2026-12-31T12:00:10Z', now)).toBe('just now')
  expect(ago('2026-12-31T11:46:00Z', now)).toBe('14 min ago')
  expect(ago('2026-12-31T09:00:00Z', now)).toBe('3 h ago')
})
test('chips show where assumed values came from', () => {
  const it: Intent = { category: 'kurta', country: 'PK', size: 'M', size_required: false, match_mode: 'similar', budget: { min: null, max: 8000, currency: 'PKR' }, detected: { country: 'assumed', size: 'profile' } }
  const c = Object.fromEntries(intentChips(it, undefined))
  expect(c.Country).toBe('Pakistan (assumed)')
  expect(c.Size).toBe('M (from profile) (nice to have)')
  expect(c.Budget).toBe('Up to PKR 8,000')
  expect(c.Color).toBeUndefined()
  expect(budgetText({ min: 10, max: null, currency: 'AED' })).toBe('From AED 10')
})
test('errors keep the server code and message', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: { code: 'quota_exceeded', message: 'All used' } }), { status: 429 })))
  await expect(api('/x')).rejects.toMatchObject({ code: 'quota_exceeded', message: 'All used', status: 429 })
  vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network') }))
  await expect(api('/x')).rejects.toBeInstanceOf(ApiError)
})
