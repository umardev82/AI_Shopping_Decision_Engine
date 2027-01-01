"""User text -> Intent. The LLM is used when configured; the rule parser is the fallback."""
import re
from typing import Literal

from pydantic import BaseModel

from app.core.countries import COUNTRIES
from app.schemas import (
    Budget,
    CategoryKey,
    Clarification,
    ColorKey,
    CountryCode,
    Currency,
    Filters,
    Gender,
    Intent,
    OccasionKey,
    Option,
    Preferences,
    SeasonKey,
    StyleKey,
)
from app.services import taxonomy as tx
from app.services.llm import LLM, LLMError, Usage

CITIES = {
    "PK": r"lahore|karachi|islamabad|rawalpindi|pindi|faisalabad|multan|peshawar|quetta|sialkot|hyderabad|gujranwala",
    "AE": r"dubai|abu dhabi|sharjah|ajman|al ain|fujairah",
}
COUNTRY_WORDS = {"PK": r"pakistan", "AE": r"uae|u\.a\.e|emirates"}
CURRENCY_WORDS = [("PKR", r"pkr|rs\.?|rupees?|rupa[yi]e?"), ("AED", r"aed|dirhams?|dhs?"), ("USD", r"usd|dollars?|\$")]
_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|hazaa?r|thousand|lakh|lac)?(?!\w|-(?!\d))")
_MULT = {"k": 1e3, "hazar": 1e3, "hazaar": 1e3, "thousand": 1e3, "lakh": 1e5, "lac": 1e5}
_CUR = r"(?:pkr|rs\.?|aed|usd|\$|rupees|rupay|dirhams?)?"
_MIN_BEFORE = re.compile(rf"(?:above|over|more than|min(?:imum)?|at least|from|kam az kam)\s*{_CUR}\s*$")
_MIN_AFTER = re.compile(rf"^\s*{_CUR}\s*(?:se (?:zyada|ziada|upar|oopar)|\+|or more|and above)")
_SEASON = r"(?:collection|edition|model|designs?|styles?|new|latest|winter|summer|spring|eid)"
_YEAR = re.compile(rf"\b20[23]\d(?=\s+{_SEASON}\b)|(?<=collection )20[23]\d\b|(?<=eid )20[23]\d\b|(?<=winter )20[23]\d\b|(?<=summer )20[23]\d\b")
_RANGE = re.compile(rf"^\s*{_CUR}\s*(?:se|to|-|–|and)\s*{_CUR}\s*$")


def rule_parse(raw: str, brands: list[str] = ()) -> Intent:
    q = " " + raw.lower().replace("’", "'") + " "
    it = Intent()
    it.category = tx.find_category(q)
    it.color = tx.find_color(q)
    occ, sty = tx.find_occasions(q), tx.find_styles(q)
    it.occasion, it.style = (occ or [None])[0], (sty or [None])[0]
    it.season = (tx.find_seasons(q) or [None])[0]
    it.gender = tx.find_gender(q)
    if it.category == "womens_suit" and not it.gender:
        it.gender = "women"

    for code in COUNTRIES:
        if m := tx.rx(CITIES[code]).search(q):
            it.country, it.city = code, {"pindi": "Rawalpindi"}.get(m.group(), m.group().title())
        elif not tx.rx(COUNTRY_WORDS[code]).search(q):
            continue
        it.country, it.detected["country"] = code, "detected"
        break
    for cur, p in CURRENCY_WORDS:
        if re.search(rf"(?<![a-z])(?:{p})(?![a-z])", q):
            it.budget.currency, it.detected["currency"] = cur, "detected"
            break

    m = re.search(r"\bsize\s*:?\s*(\d{2}(?:\.5)?|xxl|xl|xs|s|m|l)\b", q) or re.search(r"\b(\d{2}) ?(?:number|no|eu)\b", q) or re.search(r"\beu ?(\d{2})\b", q)
    if m:
        it.size = m.group(1).upper()
    b = re.sub(r"\bsize\s*:?\s*\S+|\b\d\s*-?\s*(?:piece|pcs?)\b|\b\d{2}\s*(?:number|no|eu)\b|\beu ?\d{2}\b|\b\d{2}[- ]?inch(?:es)?\b", " ", q)
    b = _YEAR.sub(" ", b)
    nums = [(float(x[1].replace(",", "")) * _MULT.get(x[2] or "", 1), x.start(), x.end()) for x in _NUM.finditer(b)]
    short = len(nums) >= 2 and nums[1][0] >= 1000 and _RANGE.match(b[nums[0][2]:nums[1][1]])  # "10-20k"
    nums = [n for i, n in enumerate(nums) if n[0] >= 20 or (short and i == 0)]
    lo = hi = None
    if len(nums) >= 2 and _RANGE.match(b[nums[0][2]:nums[1][1]]):
        a, z = nums[0][0], nums[1][0]
        if a < 1000 <= z and b[nums[0][1]:nums[0][2]].strip().isdigit() and re.search(r"k|haz|thou", b[nums[1][1]:nums[1][2]]):
            a *= 1000  # "10-20k"
        lo, hi = min(a, z), max(a, z)
    elif nums:
        v, s, e = nums[0]
        if _MIN_BEFORE.search(b[max(0, s - 22):s]) or _MIN_AFTER.match(b[e:e + 20]):
            lo = v
        else:
            hi = v
    it.budget = Budget(min=lo, max=hi, currency=it.budget.currency)

    it.brand = next((x for x in sorted(brands, key=len, reverse=True) if len(x) > 2 and tx.rx(re.escape(x.lower())).search(q)), None)
    if tx.rx(r"exact(?:ly)?|bilkul yehi|same one|yehi wala").search(q):
        it.match_mode, it.detected["match_mode"] = "exact", "detected"
    elif tx.rx(r"similar|milt[ae] jult[ae]|jais[aie]|like").search(q):
        it.detected["match_mode"] = "detected"

    known = " ".join(filter(None, [
        it.category and tx.CATEGORIES[it.category].pattern, it.color and tx.COLORS[it.color][1],
        it.occasion and tx.OCCASIONS[it.occasion][1], it.season and tx.SEASONS[it.season][1], CITIES["PK"], CITIES["AE"], tx.GENDERS["men"], tx.GENDERS["women"]]))
    kn = tx.tokens(re.sub(r"[^a-z ]", " ", known))
    skip = kn | tx.tokens(it.brand or "") | {"budget", "price", "similar", "exact", "looking", "buy", "blue", "colour", "color",
                                             "pakistan", "uae", "than", "less", "more", "max", "min", "xl", "xxl",
                                             "show", "find", "please", "online", "day", "wear", "piece", "suit"}
    it.keywords = [w for w in dict.fromkeys(re.findall(r"[a-z]{3,}", q))
                   if tx.tokens(w) and not (tx.tokens(w) & skip)][:6]
    return it


class LLMIntent(BaseModel):
    category: CategoryKey | None
    keywords: list[str]
    color: ColorKey | None
    occasion: OccasionKey | None
    season: SeasonKey | None
    style: StyleKey | None
    gender: Gender | None
    size: str | None
    budget_min: float | None
    budget_max: float | None
    currency: Currency | None
    country: CountryCode | None
    city: str | None
    brand: str | None
    match_mode: Literal["exact", "similar"] | None


def _from_llm(o: LLMIntent) -> Intent:
    lo, hi = o.budget_min or None, o.budget_max or None
    if lo and hi and lo > hi:
        lo, hi = hi, lo
    det = {k: "detected" for k, v in (("country", o.country), ("currency", o.currency), ("match_mode", o.match_mode)) if v}
    return Intent(category=o.category, keywords=[k[:40].lower() for k in o.keywords[:6]], color=o.color,
                  occasion=o.occasion, season=o.season, style=o.style, gender=o.gender, size=o.size[:10].upper() if o.size else None,
                  budget=Budget(min=lo, max=hi, currency=o.currency or "PKR"), country=o.country or "PK",
                  city=o.city[:60] if o.city else None, brand=o.brand[:80] if o.brand else None,
                  match_mode=o.match_mode or "similar", detected=det)


async def parse(raw: str, filters: Filters, prefs: Preferences, brands: list[str], llm: LLM | None,
                usage: Usage) -> tuple[Intent, str]:
    it, parser = None, "rules"
    if llm:
        try:
            it, parser = _from_llm(await llm.structured("intent", f"<message>{raw}</message>", LLMIntent, usage)), "ai"
        except (LLMError, ValueError):
            parser = "rules_fallback"
    it = it or rule_parse(raw, brands)
    return apply_context(it, filters, prefs), parser


def _clean(v: str | None) -> str:
    """Plain words only, so a typed value cannot change how a search engine reads the query."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s&'.-]|(?<!\w)-", " ", v or "")).strip()


def _custom(it: Intent, f: Filters) -> None:
    """Typed values. Ones we know ("loafers", "teal") use our lists, and the exact word is kept as a search word."""
    words = []
    if not f.category and (item := _clean(f.custom_item)):
        # The last word names the thing: "running shoes" are shoes, a "shoe rack" is not.
        known = tx.find_category(item) if tx.find_category(item.split()[-1]) else None
        it.category, it.item = known, None if known else item
        it.detected["category"] = "chosen"
        words += [item] if known else []
    if not f.color and (color := _clean(f.custom_color)):
        it.color, it.detected["color"] = tx.find_color(color), "chosen"
        words.append(color)
    if not f.style and (style := _clean(f.custom_style)):
        it.style, it.detected["style"] = next(iter(tx.find_styles(style)), None), "chosen"
        words.append(style)
    if words:
        it.keywords = list(dict.fromkeys(w.lower() for w in [*words, *it.keywords]))[:12]


def apply_context(it: Intent, f: Filters, prefs: Preferences) -> Intent:
    """Explicit filters win over text. Profile values only fill gaps, and are marked as such."""
    for k in ("category", "color", "occasion", "season", "style", "gender", "size", "brand", "country"):
        if v := getattr(f, k):
            setattr(it, k, v.upper() if k == "size" else v)
            it.detected[k] = "chosen"
    _custom(it, f)
    if it.category:
        it.item = None
    if it.occasion == "winter":  # a season, kept among the occasions for older searches
        it.season, it.occasion = it.season or "winter", None
    if "country" not in it.detected:
        it.country = prefs.country or "PK"
        it.detected["country"] = "profile" if prefs.country else "assumed"
    cur = it.budget.currency if it.detected.get("currency") else COUNTRIES[it.country].currency
    it.detected.setdefault("currency", "assumed")
    lo = f.budget_min if f.budget_min is not None else it.budget.min
    hi = f.budget_max if f.budget_max is not None else it.budget.max
    it.budget = Budget(min=lo or None, max=hi, currency=cur)
    if not it.size and it.category:
        kind = tx.CATEGORIES[it.category].sizes
        s = prefs.shoe_size if kind == "shoe" else prefs.clothing_size if kind == "clothing" else None
        if s:
            # A saved size is a preference, not something this request demanded.
            it.size, it.size_required, it.detected["size"] = s, False, "profile"
    return it


def clarify(it: Intent, asked: set[str]) -> Clarification | None:
    """At most one short question at a time, and only for what the search really needs."""
    if not it.category and not it.item and "category" not in asked:
        return Clarification(key="category", question="What are you looking for?",
                             hint="Pick a category so we search the right retailers.",
                             options=[Option(value=c.key, label=c.label) for c in tx.CATEGORIES.values()])
    if asked - {"category"}:
        return None
    b, c = it.budget, COUNTRIES[it.country]
    if b.min is None and b.max is None:
        steps = c.budget_steps if b.currency == c.currency else [(0, 50), (50, 100), (100, 200)]
        return Clarification(key="budget", question="What is your budget?",
                             hint="Optional, but it helps us filter and rank better.",
                             options=[Option(value=f"{a}-{z}", label=f"{b.currency} {a:,} to {z:,}" if a else f"Under {b.currency} {z:,}")
                                      for a, z in steps])
    if it.category in tx.ANY_SHOE and not it.size:
        return Clarification(key="size", question="Which shoe size (EU)?",
                             hint="Products that list sizes without yours will be left out.",
                             options=[Option(value=str(s), label=str(s)) for s in range(36, 47)])
    if it.brand and "match_mode" not in it.detected:
        return Clarification(key="match_mode", question=f"Only {it.brand}, or similar products too?",
                             hint="Tell us whether close alternatives are welcome.",
                             options=[Option(value="exact", label=f"Only {it.brand}"), Option(value="similar", label="Similar is fine")])
    return None


def apply_answer(it: Intent, key: str, answer: str | None) -> Intent:
    it = it.model_copy(deep=True)
    if answer:
        if key == "category":
            if answer not in tx.CATEGORIES:
                raise ValueError("unknown category")
            it.category = answer
        elif key == "size":
            it.size = answer.upper()[:10]
        elif key == "match_mode":
            if answer not in ("exact", "similar"):
                raise ValueError("unknown match mode")
            it.match_mode = answer
        elif key == "budget":
            m = re.fullmatch(r"(\d+)-(\d+)", answer)
            if not m:
                raise ValueError("budget must look like 5000-15000")
            it.budget = Budget(min=float(m[1]) or None, max=float(m[2]), currency=it.budget.currency)
        it.detected[key] = "answered"
    return Intent.model_validate(it.model_dump())
