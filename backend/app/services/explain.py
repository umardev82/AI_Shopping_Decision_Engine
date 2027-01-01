"""Optional one-line AI summaries, built from scores and reasons only and checked before use."""
import json
import re

from pydantic import BaseModel

from app.schemas import ResultCard
from app.services.llm import LLM, LLMError, Usage

BANNED = re.compile(r"\b(?:guarantee\w*|best in the market|best product|tested|certified|100%|always|perfect)\b", re.I)


class Line(BaseModel):
    offer_id: str
    sentence: str


class Lines(BaseModel):
    lines: list[Line]


UNCONFIRMED = re.compile(r"n[o']t (?:\w+ )?(?:confirm|state|list|mention|show|say|found|specif)\w*|unconfirmed|no size", re.I)


def _numbers(s: str) -> set[str]:
    out = {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", s)}
    return out | {n[:-3] for n in out if n.endswith(".00")}


def supported(sentence: str, facts: str, query: str = "") -> bool:
    """Reject a sentence with a number that is not in the facts, or with a banned claim.
    A number from the shopper's request ("size 42") may appear only to say that it is not confirmed."""
    extra = _numbers(sentence) - _numbers(facts)
    if extra and not (extra <= _numbers(query) and UNCONFIRMED.search(sentence.replace("’", "'"))):
        return False
    return not BANNED.search(sentence) and 10 < len(sentence) <= 260


async def summarize(cards: list[ResultCard], query: str, llm: LLM, usage: Usage) -> dict[str, str]:
    facts = {str(c.offer.offer_id): json.dumps({
        "offer_id": str(c.offer.offer_id), "title": c.offer.title, "rank": c.rank, "price": f"{c.offer.currency} {c.offer.price_amount}",
        "labels": c.labels, "scores": {"match": c.match_score, "quality_evidence": c.quality_score, "value": c.value_score},
        "why": [r.text for r in c.why], "why_not": [r.text for r in c.why_not], "trade_off": c.trade_off}) for c in cards[:3]}
    if not facts:
        return {}
    try:
        out = await llm.structured("explain", f"<request>{query}</request>\n<products>[{', '.join(facts.values())}]</products>", Lines, usage)
    except LLMError:
        return {}
    return {x.offer_id: x.sentence.strip() for x in out.lines if x.offer_id in facts and supported(x.sentence, facts[x.offer_id], query)}
