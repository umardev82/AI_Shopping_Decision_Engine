"""Turn raw page values into one comparable form. Unknown stays None; nothing is guessed."""
import hashlib
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.countries import COUNTRIES

TRACKING = re.compile(r"^(utm_|gclid|fbclid|msclkid|srsltid|ref$|source$|_pos$|_sid$|_ss$|_psq$|_fid$|pr_|variant$|currency$)")
ISO = {"PKR", "AED", "USD", "GBP", "EUR", "SAR", "INR"}
SIZE_WORDS = {"small": "S", "medium": "M", "large": "L", "x-large": "XL", "extra large": "XL", "xx-large": "XXL",
              "2xl": "XXL", "x-small": "XS", "extra small": "XS", "3xl": "XXXL"}


def canonical_url(url: str) -> str:
    p = urlsplit(url)
    path = re.sub(r"/collections/[^/]+(?=/products/)", "", p.path).rstrip("/") or "/"
    q = urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k.lower())))
    return urlunsplit(("https", p.hostname.lower() if p.hostname else "", path, q, ""))


def domain_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def parse_price(raw: str | int | float | None) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    m = re.search(r"\d[\d.,\s]*", str(raw))
    if not m:
        return None
    s = re.sub(r"\s", "", m.group()).rstrip(".,")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", ".") if re.fullmatch(r"\d+,\d{2}", s) else s.replace(",", "")
    elif s.count(".") > 1 or re.fullmatch(r"[1-9]\d{0,2}\.\d{3}", s):
        s = s.replace(".", "")
    try:
        v = Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return v if 0 < v < Decimal("1e11") else None


def parse_currency(code: str | None, price_text: str | None, country: str | None) -> str | None:
    """An ISO code wins. A bare symbol counts only when the retailer's country agrees."""
    if code and code.strip().upper() in ISO:
        return code.strip().upper()
    t = f"{code or ''} {price_text or ''}".upper()
    for iso in ISO:
        if re.search(rf"\b{iso}\b", t):
            return iso
    if re.search(r"\bRS\.?(?=\W|\d)|₨", t) and country == "PK":
        return "PKR"
    if re.search(r"\bDHS?\b|د\.إ", t) and country == "AE":
        return "AED"
    return None  # "$" alone is ambiguous on purpose


def parse_availability(raw: str | None) -> str:
    t = re.sub(r"[^a-z]", "", (raw or "").lower().rsplit("/", 1)[-1])
    if t in ("instock", "limitedavailability", "onlineonly", "instoreonly", "available"):
        return "in_stock"
    if t in ("outofstock", "soldout", "discontinued", "oos"):
        return "out_of_stock"
    if t in ("preorder", "presale", "backorder"):
        return "preorder"
    return "unknown"


def normalize_size(raw: str) -> str | None:
    s = raw.strip().lower()
    s = re.sub(r"^(?:size|eu|eur)\s*[:\-]?\s*", "", s)
    if s in SIZE_WORDS:
        return SIZE_WORDS[s]
    if re.fullmatch(r"x{0,3}s|m|x{0,4}l", s):
        return s.upper()
    if m := re.fullmatch(r"(\d{2}(?:\.5)?)(?:\s*(?:eu|eur|/.*))?", s):
        return m[1]
    return None


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def dedupe_key(title: str, brand: str | None, color: str | None, gtin: str | None, domain: str) -> str:
    """GTIN joins retailers. Without a GTIN and a brand, products never merge across retailers."""
    base = f"gtin:{gtin}" if gtin else f"{norm_title(title)}|{norm_title(brand) if brand else domain}|{color or ''}"
    return hashlib.sha256(base.encode()).hexdigest()


def currency_for(country: str) -> str:
    return COUNTRIES[country].currency
