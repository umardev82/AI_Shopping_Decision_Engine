"""Score the intent parser on 100 prompts: python -m evals.run_intent [--ai]

--ai uses the OpenAI parser and needs OPENAI_API_KEY. It makes about 100 paid calls.
The expected values are a first draft. A person should review them before they decide a release.
"""
import asyncio
import sys
from collections import Counter
from pathlib import Path

from app.schemas import Filters, Intent, Preferences
from app.services.intent import apply_context, parse, rule_parse
from app.services.llm import Usage, get_llm

DATA = Path(__file__).with_name("intent_100.tsv")


def rows() -> list[tuple[str, dict[str, str]]]:
    out = []
    for line in DATA.read_text("utf8").splitlines():
        q, want = line.split("\t")
        out.append((q, dict(x.split("=") for x in want.split())))
    return out


def got(it: Intent) -> dict[str, str]:
    def s(v):
        return "none" if v is None else str(int(v)) if isinstance(v, float) else str(v).replace(" ", "_")
    if it.season == "winter" and not it.occasion:
        it.occasion = "winter"  # the prompts were labelled before "season" had its own field
    return {**{k: s(getattr(it, k)) for k in ("category", "color", "occasion", "style", "gender", "size", "city", "country")},
            "min": s(it.budget.min), "max": s(it.budget.max), "currency": it.budget.currency, "mode": it.match_mode}


def score(pairs) -> tuple[Counter, Counter, list[str]]:
    ok, total, wrong = Counter(), Counter(), []
    for q, want, it in pairs:
        g = got(it)
        for k, v in want.items():
            total[k] += 1
            ok[k] += g[k] == v
            if g[k] != v:
                wrong.append(f"{k}: want {v}, got {g[k]}  <- {q}")
    return ok, total, wrong


async def main():
    data = rows()
    if "--ai" in sys.argv:
        llm, usage, sem = get_llm(), Usage(), asyncio.Semaphore(5)
        if not llm:
            sys.exit("OPENAI_API_KEY is not set")

        async def one(q):
            async with sem:
                return await parse(q, Filters(), Preferences(), [], llm, usage)
        res = await asyncio.gather(*(one(q) for q, _ in data))
        print("parsers used:", dict(Counter(p for _, p in res)), "| tokens:", vars(usage))
        its = [it for it, _ in res]
    else:
        its = [apply_context(rule_parse(q), Filters(), Preferences()) for q, _ in data]
    ok, total, wrong = score((q, w, it) for (q, w), it in zip(data, its, strict=True))
    for k in total:
        print(f"{k:10} {ok[k]:3}/{total[k]:<3} {ok[k] / total[k]:.0%}")
    print(f"{'all':10} {ok.total()}/{total.total()} {ok.total() / total.total():.1%}")
    print("\n".join(wrong))


if __name__ == "__main__":
    asyncio.run(main())
