import { useApp } from '../state'

export function HowPage() {
  const { options: o } = useApp()
  return <div className="wrap band"><h2>How it works</h2>
    <ol className="steps3">
      <li><h3>We read your request</h3><p className="mut">{o?.ai_parser ? 'AI turns your words into a list of needs' : 'We turn your words into a list of needs'}: category, color, budget, occasion, size. You can correct it at any time.</p></li>
      <li><h3>We check product pages</h3><p className="mut">We open retailer product pages and record price, stock, material, sizes and ratings, each with its source and time.</p></li>
      <li><h3>We remove what doesn't fit</h3><p className="mut">Products over your budget, out of stock or without your size are left out. You can see which ones and why.</p></li>
      <li><h3>We rank with fixed rules</h3><p className="mut">The same products always get the same order. Missing facts lower the confidence. They are never filled in.</p></li>
    </ol>
    <div className="two" style={{ marginTop: 40 }}>
      <div><h3>What the scores mean</h3><ul><li><b>Personal match:</b> how well the product fits what you asked for.</li><li><b>Quality evidence:</b> what the material, ratings, reviews and care details suggest. It is not a lab test.</li><li><b>Value:</b> the price compared with the quality evidence, among these results.</li></ul></div>
      <div><h3>What to keep in mind</h3><ul><li>We search a limited set of retailers, so a better product may exist elsewhere.</li><li>Prices and stock can change after we check. The retailer's page is always right.</li><li>Try-on pictures show the look, not the fit.</li><li>Sponsored products are labelled and have no score.</li></ul></div>
    </div></div>
}
