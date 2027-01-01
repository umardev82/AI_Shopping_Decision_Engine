"""Extract product facts from HTML in the order the spec sets:
JSON-LD -> Open Graph -> visible content -> LLM text. Every value keeps its raw text and source.
"""
import html
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from bs4 import BeautifulSoup
from pydantic import BaseModel

from app.services import taxonomy as tx
from app.services.llm import LLM, LLMError, Usage

CONFIDENCE = {"jsonld": .97, "og": .90, "dom": .85, "provider": .80, "shopping": .75, "llm": .50}


@dataclass
class Fact:
    raw: str
    value: Any
    source: str
    confidence: float


@dataclass
class Extracted:
    is_product: bool = False
    facts: dict[str, Fact] = field(default_factory=dict)
    reviews: list[str] = field(default_factory=list)
    description: str = ""
    text: str = ""

    def put(self, name: str, raw: Any, source: str, value: Any = None, confidence: float | None = None):
        """First source wins, because sources are read from most to least reliable."""
        if raw in (None, "", [], {}) or name in self.facts:
            return
        self.facts[name] = Fact(str(raw)[:2000], raw if value is None else value, source, confidence or CONFIDENCE[source])

    def get(self, name: str) -> Any:
        f = self.facts.get(name)
        return f.value if f else None


def _walk(node: Any) -> Iterator[dict]:
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)
    elif isinstance(node, dict):
        yield node
        for k in ("@graph", "mainEntity", "itemListElement"):
            if k in node:
                yield from _walk(node[k])


def _types(n: dict) -> set[str]:
    t = n.get("@type", [])
    return {str(x).rsplit("/", 1)[-1] for x in (t if isinstance(t, list) else [t])}


def _s(v: Any) -> str | None:
    if isinstance(v, list):
        v = ", ".join(filter(None, (_s(x) for x in v)))
    if isinstance(v, dict):
        v = v.get("name") or v.get("url") or v.get("@value") or v.get("value")
    return html.unescape(str(v)).strip() or None if v not in (None, "") else None


def _list(v: Any) -> list:
    return v if isinstance(v, list) else [v] if v else []


def plain(h: str) -> str:
    return re.sub(r"\s+", " ", BeautifulSoup(h or "", "html.parser").get_text(" ")).strip()


def _is_product_list(soup: BeautifulSoup) -> bool:
    """A category page can describe every product on it. Taking the first one would show the wrong product for this link."""
    og = soup.find("meta", attrs={"property": "og:type"})
    if og and "product" in str(og.get("content")).lower():
        return False
    names, is_list = set(), False
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            nodes = list(_walk(json.loads(tag.string or tag.get_text() or "", strict=False)))
        except (json.JSONDecodeError, RecursionError):
            continue
        for n in nodes:
            is_list |= bool(_types(n) & {"ItemList", "CollectionPage"})
            if "Product" in _types(n):
                names.add(_s(n.get("name")))
    return is_list and len(names) > 3


def _jsonld(soup: BeautifulSoup, ex: Extracted):
    nodes = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            nodes += list(_walk(json.loads(tag.string or tag.get_text() or "", strict=False)))
        except (json.JSONDecodeError, RecursionError):
            continue
    prods = [n for n in nodes if _types(n) & {"Product", "ProductGroup"}]
    if not prods:
        return
    # A page may carry several Product blocks (theme plus review app). The one with offers leads.
    prods.sort(key=lambda n: ("offers" in n or "hasVariant" in n), reverse=True)
    ex.is_product = True
    variants = [v for p in prods[:1] for v in _list(p.get("hasVariant")) if isinstance(v, dict)]
    lead = prods[0]
    name = _s(lead.get("name"))
    same = [p for p in prods if p is lead or not p.get("name") or _s(p.get("name")) == name]
    offers = []
    for o in [o for n in (lead, *variants) for o in _list(n.get("offers"))]:
        if isinstance(o, dict):
            offers += [x for x in _list(o.get("offers")) if isinstance(x, dict)] or [o]
    for p in same:
        ex.put("title", _s(p.get("name")), "jsonld")
        ex.put("brand", _s(p.get("brand")), "jsonld")
        ex.put("sku", _s(p.get("sku")), "jsonld")
        ex.put("material", _s(p.get("material")), "jsonld")
        ex.put("color", _s(p.get("color")), "jsonld")
        for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8"):
            if re.fullmatch(r"\d{8,14}", _s(p.get(k)) or ""):
                ex.put("gtin", _s(p.get(k)), "jsonld")
        img = next((u for u in (_s(i.get("contentUrl") or i.get("url")) if isinstance(i, dict) else _s(i)
                                for i in _list(p.get("image"))) if u), None)
        ex.put("image", img, "jsonld")
        ex.description = ex.description or plain(_s(p.get("description")) or "")
        ar = p.get("aggregateRating")
        if isinstance(ar, dict):
            try:
                val = float(str(ar.get("ratingValue")).replace(",", "."))
                cnt = int(float(ar.get("reviewCount") or ar.get("ratingCount") or 0))
                scale = float(ar.get("bestRating") or 5)
                if cnt > 0 and 0 < val <= scale:
                    ex.put("rating", f"{val:g} / {scale:g} ({cnt} reviews)", "jsonld", (val, scale, cnt))
            except (TypeError, ValueError):
                pass
        for r in _list(p.get("review")):
            if isinstance(r, dict) and (b := _s(r.get("reviewBody"))):
                ex.reviews.append(plain(b))
    live = [o for o in offers if "instock" in re.sub(r"[^a-z]", "", str(o.get("availability", "")).lower())] or offers
    if live:
        o = live[0]
        spec = next((x for x in _list(o.get("priceSpecification")) if isinstance(x, dict)), {})
        price = o.get("price") or o.get("lowPrice") or spec.get("price")
        cur = _s(o.get("priceCurrency") or spec.get("priceCurrency"))
        if price not in (None, "", 0, "0"):
            ex.put("price", f"{cur or ''} {price}".strip(), "jsonld", (str(price), cur))
        ex.put("availability", _s(o.get("availability")), "jsonld")
        ex.put("sku", _s(o.get("sku")), "jsonld")
    sizes = [s for v in variants if (s := _s(v.get("size")))] or [s for p in same for s in _list(p.get("size")) if isinstance(s, str)]
    if sizes:
        ex.put("sizes", ", ".join(dict.fromkeys(sizes)), "jsonld", list(dict.fromkeys(sizes)))
    names = [str(x) for n in (*variants, *offers) for x in [n.get("name")] if x]
    if names and "sizes" not in ex.facts:
        # Variant names such as "Oxford - Black / 42"
        parts = [seg.strip() for n in names for seg in re.split(r"\s+-\s+|/", n)]
        ex.put("sizes", ", ".join(dict.fromkeys(names))[:600], "jsonld", list(dict.fromkeys(parts)), .9)


def _og(soup: BeautifulSoup, ex: Extracted):
    meta = {}
    for m in soup.find_all("meta"):
        k = (m.get("property") or m.get("name") or "").lower()
        if k and m.get("content") and k not in meta:
            meta[k] = html.unescape(m["content"]).strip()
    price = meta.get("product:price:amount") or meta.get("og:price:amount")
    if price or meta.get("og:type") in ("product", "og:product", "product.item"):
        ex.is_product = True
    ex.put("title", meta.get("og:title"), "og")
    ex.put("image", meta.get("og:image:secure_url") or meta.get("og:image"), "og")
    if price:
        cur = meta.get("product:price:currency") or meta.get("og:price:currency")
        ex.put("price", f"{cur or ''} {price}".strip(), "og", (price, cur))
    ex.put("availability", meta.get("product:availability") or meta.get("og:availability"), "og")
    ex.put("brand", meta.get("product:brand") or meta.get("og:brand"), "og")
    ex.put("color", meta.get("product:color"), "og")
    ex.put("material", meta.get("product:material"), "og")
    ex.description = ex.description or plain(meta.get("og:description") or meta.get("description") or "")


LABELS = {
    "material": r"materials?|fabric(?: type)?|composition|upper(?: material)?|shell|shirt fabric",
    "color": r"colou?rs?(?: type)?",
}
JUNK = "script,style,noscript,template,svg,header,footer,nav,iframe,[hidden]"
RELATED = re.compile(r"related|recommend|recently|upsell|cross-?sell|you-may|cart-drawer|also-like", re.I)


def _dom(soup: BeautifulSoup, ex: Extracted):
    # Read size selectors first: themes keep them inside the main form.
    sizes = []
    for el in soup.select("select, fieldset, [data-option-name], .swatch"):
        lab = " ".join(filter(None, [el.get("name"), el.get("id"), el.get("aria-label"), el.get("data-option-name"),
                                     (el.find(["legend", "label"]) or el).get_text(" ", strip=True)[:40]])).lower()
        if "size" not in lab:
            continue
        opts = [o.get_text(strip=True) for o in el.find_all("option")] or \
               [i.get("value", "") for i in el.find_all("input", type="radio")] or \
               [b.get_text(strip=True) for b in el.find_all("button")]
        sizes += [o for o in opts if o]
        if sizes:
            break
    h1 = soup.find("h1")
    for t in soup.select(JUNK):
        t.decompose()
    for t in soup.find_all(["section", "div", "aside"], class_=RELATED) + soup.find_all(["section", "div", "aside"], id=RELATED):
        if not t.decomposed:
            t.decompose()
    ex.put("title", h1.get_text(" ", strip=True) if h1 and not h1.decomposed else None, "dom")
    if sizes:
        ex.put("sizes", ", ".join(dict.fromkeys(sizes)), "dom", list(dict.fromkeys(sizes)))
    p = soup.select_one("[itemprop=price]")
    if p:
        ex.is_product = True
        cur = soup.select_one("[itemprop=priceCurrency]")
        raw = p.get("content") or p.get_text(" ", strip=True)
        ex.put("price", raw, "dom", (raw, cur.get("content") if cur else None))
    lines = [re.sub(r"\s+", " ", x).strip() for x in soup.get_text("\n").split("\n")]
    lines = [x for x in lines if x]
    ex.text = "\n".join(lines)
    for i, line in enumerate(lines):
        for f, pat in LABELS.items():
            if m := re.match(rf"^(?:{pat})\s*(?:[:\-–]\s*(.*))?$", line, re.I):
                val = (m[1] or (lines[i + 1] if i + 1 < len(lines) else "")).strip()
                ok = tx.find_material(val) if f == "material" else tx.find_color(val)
                if ok and len(val) <= 160:
                    ex.put(f, val, "dom")


def _derived(ex: Extracted):
    """Facts stated inside the title or description, quoted from where they were found."""
    title = ex.get("title") or ""
    tsrc = ex.facts["title"].source if "title" in ex.facts else "dom"
    if "color" not in ex.facts and tx.find_color(title):
        ex.put("color", title, tsrc, confidence=.80)
    body = f"{title}. {ex.description}"
    if "material" not in ex.facts:
        for sent in re.split(r"(?<=[.!?;•])\s+|\n", ex.description):
            if tx.find_material(sent):
                ex.put("material", sent.strip()[:200], "dom", confidence=.80)
                break
        else:
            if tx.find_material(title):
                ex.put("material", title, tsrc, confidence=.75)
    for src in (title, str(ex.get("brand") or ""), ex.description):
        if g := tx.find_gender(src):
            ex.put("gender", src[:300], "dom", g, .75)
            break
    care = tx.find_care(ex.description) or tx.find_care(ex.text)
    ex.put("care", care, "dom")
    occ = tx.find_occasions(body)
    if occ:
        ex.put("occasions", body[:300], "dom", occ, .75)
    if sea := tx.find_seasons(body):
        ex.put("seasons", body[:300], "dom", sea, .75)
    sty = tx.find_styles(body)
    if sty:
        ex.put("styles", body[:300], "dom", sty, .75)


def parse_html(body: str, via: str = "direct") -> Extracted:
    soup = BeautifulSoup(body, "html.parser")
    ex = Extracted()
    if _is_product_list(soup):
        return ex
    _jsonld(soup, ex)
    _og(soup, ex)
    _dom(soup, ex)
    _derived(ex)
    if via == "provider":
        for f in ex.facts.values():
            f.source, f.confidence = "provider", min(f.confidence, CONFIDENCE["provider"])
    return ex


def parse_listing(d: dict[str, Any]) -> Extracted:
    """Facts from a Google listing, for shops whose own page we could not read. Labelled as such in the evidence."""
    ex = Extracted(is_product=True, description=str(d.get("description") or ""))
    ex.put("title", d.get("title"), "shopping")
    if d.get("price"):
        ex.put("price", d["price"], "shopping", (d["price"], d.get("currency")))
    ex.put("availability", d.get("availability"), "shopping")
    ex.put("brand", d.get("brand"), "shopping")
    ex.put("image", d.get("image"), "shopping")
    r, n = d.get("rating"), d.get("reviews")
    if isinstance(r, (int, float)) and isinstance(n, int) and 0 < r <= 5 and n > 0:
        ex.put("rating", f"{r} / 5 ({n} reviews)", "shopping", (float(r), 5.0, n))
    _derived(ex)
    for f in ex.facts.values():
        f.source, f.confidence = "shopping", min(f.confidence, CONFIDENCE["shopping"])
    return ex


class Quoted(BaseModel):
    value: str
    quote: str


class LLMFacts(BaseModel):
    material: Quoted | None
    color: Quoted | None
    sizes: Quoted | None


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


async def llm_fill(ex: Extracted, wanted: list[str], llm: LLM, usage: Usage) -> bool:
    """Ask the model only for missing fields, and keep a value only if its quote is really on the page."""
    if not wanted or len(ex.text) < 80:
        return False
    try:
        out = await llm.structured("extract", f"Fields needed: {', '.join(wanted)}\n<page>\n{ex.text[:24000]}\n</page>", LLMFacts, usage)
    except LLMError:
        return False
    page = _squash(ex.text)
    for f in wanted:
        q: Quoted | None = getattr(out, f, None)
        if not q or len(q.quote.strip()) < 2 or _squash(q.quote) not in page:
            continue
        if f == "sizes":
            vals = [v for v in re.split(r"[,/|\s]+", q.quote) if v]
            ex.put("sizes", q.quote, "llm", vals)
        elif (tx.find_material if f == "material" else tx.find_color)(q.quote):
            ex.put(f, q.quote, "llm")
    return True
