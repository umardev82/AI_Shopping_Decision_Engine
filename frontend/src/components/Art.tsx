import { useId, useState } from 'react'
import { safeUrl } from '../format'

export const HEX: Record<string, string> = { navy: '#22315f', black: '#1d1e22', white: '#efefeb', offwhite: '#e8e0cb', tan: '#b27a45', beige: '#d3bf9c', brown: '#6e4527', maroon: '#7b2131', red: '#b8242b', pink: '#e58bb2', purple: '#7a5aa8', green: '#14775a', grey: '#8b909a', silver: '#c3c7ce', gold: '#c8a24a', yellow: '#d9b02f', blue: '#86bfe6' }
const LIGHT = ['white', 'offwhite', 'silver', 'gold', 'yellow', 'blue', 'pink', 'beige']
const SHIRT = 'M70 24L88 18Q100 28 112 18L130 24L164 50L148 72L136 62V136H64V62L52 72L36 50Z'

/** A plain drawing by category and color. Used when a retailer gives no usable photo. */
export function Art({ category, color, title }: { category: string | null; color: string | null; title: string }) {
  const id = useId().replace(/[^a-z0-9]/gi, '')
  const c = HEX[color ?? ''] ?? '#8b909a', light = LIGHT.includes(color ?? '')
  const dk = 'rgba(0,0,0,.2)', lt = 'rgba(255,255,255,.32)', emb = light ? 'rgba(110,70,20,.5)' : 'rgba(255,255,255,.5)'
  let s
  if (category === 'formal_shoes' || category === 'sandals') s = <><ellipse cx="100" cy="129" rx="80" ry="6" fill="rgba(0,0,0,.14)" /><path d="M22 112C20 98 34 90 52 88L90 82C102 66 122 58 142 60C162 62 175 76 177 96L178 114Z" fill={c} /><path d="M22 112C22 106 60 104 178 106L178 114Z" fill={dk} /><path d="M100 76C112 66 126 62 142 63" stroke={lt} strokeWidth="4" fill="none" strokeLinecap="round" /><path d="M98 84l18 8M104 79l18 8M110 74l18 8" stroke={light ? dk : lt} strokeWidth="2.5" strokeLinecap="round" /><rect x="18" y="112" width="162" height="9" rx="4.5" fill="#2a2320" /><rect x="148" y="112" width="32" height="15" rx="3" fill="#2a2320" /></>
  else if (category === 'sneakers') s = <><ellipse cx="100" cy="132" rx="82" ry="6" fill="rgba(0,0,0,.14)" /><path d="M20 108C20 94 34 86 54 84L86 80C98 62 122 54 146 58C166 62 178 78 179 98L180 108Z" fill={c} stroke="rgba(0,0,0,.18)" /><path d="M66 98C96 94 126 82 150 68" stroke={light ? '#1f7a4d' : '#f2f2ee'} strokeWidth="7" fill="none" strokeLinecap="round" /><path d="M92 80l16 8M98 74l16 8M104 69l16 8" stroke="rgba(0,0,0,.25)" strokeWidth="2.5" strokeLinecap="round" /><rect x="16" y="106" width="168" height="18" rx="9" fill="#fafaf7" stroke="rgba(0,0,0,.18)" /></>
  else if (category === 'kurta') s = <><path d="M70 20L88 14Q100 24 112 14L130 20L162 46L148 64L136 56L138 142L62 142L64 56L52 64L38 46Z" fill={c} stroke="rgba(0,0,0,.12)" /><path d="M100 56V142H138L136 56Z" fill="rgba(0,0,0,.08)" /><path d="M100 22V72" stroke={dk} strokeWidth="2" /><path d="M66 126H136M88 22Q100 34 112 22" stroke={emb} strokeWidth="4" strokeDasharray="2 5" strokeLinecap="round" fill="none" /></>
  else if (category === 'womens_suit' || category === 'dress') s = <><defs><pattern id={id} width="12" height="12" patternUnits="userSpaceOnUse"><circle cx="3" cy="3" r="1.8" fill={emb} /><circle cx="9" cy="9" r="1.2" fill={emb} /></pattern></defs>{[c, `url(#${id})`].map((f) => <path key={f} d="M76 18Q100 30 124 18L150 36L142 56L132 50L142 142L58 142L68 50L58 56L50 36Z" fill={f} />)}<path d="M100 50L142 142H100Z" fill="rgba(0,0,0,.07)" /></>
  else if (category === 'bag') s = <><ellipse cx="100" cy="140" rx="70" ry="5" fill="rgba(0,0,0,.14)" /><path d="M72 60C72 24 128 24 128 60" stroke={c} strokeWidth="8" fill="none" /><path d="M44 58H156L166 136H34Z" fill={c} /><path d="M100 58H156L166 136H100Z" fill="rgba(0,0,0,.1)" /><rect x="88" y="72" width="24" height="10" rx="3" fill={lt} /></>
  else if (category === 'watch') s = <><rect x="82" y="6" width="36" height="52" rx="7" fill={color === 'silver' ? '#b8bcc4' : c} /><rect x="82" y="112" width="36" height="34" rx="7" fill={color === 'silver' ? '#b8bcc4' : c} /><circle cx="100" cy="85" r="38" fill="#c8ccd3" /><circle cx="100" cy="85" r="31" fill="#f3f3ef" /><path d="M100 85V62M100 85L116 94" stroke="#222" strokeWidth="3" strokeLinecap="round" /></>
  else if (category === 'trousers') s = <><path d="M68 16H132L142 140H110L100 58L90 140H58Z" fill={c} /><path d="M68 16H132L133 28H67Z" fill={dk} /></>
  else if (category) s = <><path d={SHIRT} fill={c} stroke="rgba(0,0,0,.12)" />{category !== 'tshirt' && <path d="M100 28V136" stroke={dk} strokeWidth={category === 'jacket' ? 4 : 2} />}<path d="M88 18Q100 34 112 18" stroke={dk} strokeWidth="3" fill="none" /></>
  else s = <path d="M60 50H140L148 128H52ZM80 50C80 26 120 26 120 50" fill="none" stroke="#8b909a" strokeWidth="5" strokeLinejoin="round" />
  return <svg viewBox="0 0 200 150" role="img" aria-label={`Illustration of ${title}`}><rect width="200" height="150" fill="var(--tile)" />{s}</svg>
}

export function ProductImage({ offer }: { offer: { image_url: string | null; title: string; category: string | null; color_family: string | null } }) {
  const [bad, setBad] = useState<string | null>(null)
  const src = safeUrl(offer.image_url)
  if (!src || bad === src) return <Art category={offer.category} color={offer.color_family} title={offer.title} />
  return <img src={src} alt={offer.title} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(src)} />
}
