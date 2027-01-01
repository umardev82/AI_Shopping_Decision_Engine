import pytest

from app.schemas import Filters, Intent, Preferences
from app.services.intent import LLMIntent, apply_answer, apply_context, clarify, parse, rule_parse
from app.services.llm import LLMError, Usage

CASES = [
    ("Navy blue formal shoes for a wedding in Lahore, under 25,000 PKR", dict(category="formal_shoes", color="navy", occasion="wedding", city="Lahore", country="PK"), (None, 25000, "PKR")),
    ("Mujhay Lahore mein shaadi ke liye 25,000 PKR tak navy blue formal shoes chahiye", dict(category="formal_shoes", color="navy", occasion="wedding"), (None, 25000, "PKR")),
    ("Cotton kurta for Eid in Karachi, under 8k", dict(category="kurta", occasion="eid", city="Karachi"), (None, 8000, "PKR")),
    ("Women's lawn suit for Eid, under 10,000", dict(category="womens_suit", gender="women"), (None, 10000, "PKR")),
    ("Running shoes, size 42, under 5,000", dict(category="sneakers", size="42", occasion="sport"), (None, 5000, "PKR")),
    ("Navy leather oxford shoes in Dubai up to 300 AED", dict(category="formal_shoes", country="AE", city="Dubai"), (None, 300, "AED")),
    ("black leather bag 10,000 to 20,000", dict(category="bag", color="black"), (10000, 20000, "PKR")),
    ("jacket 10-20k", dict(category="jacket"), (10000, 20000, "PKR")),
    ("watch above 15000", dict(category="watch"), (15000, None, "PKR")),
    ("15k se zyada wali ghari", dict(category="watch"), (15000, None, "PKR")),
    ("3 piece lawn suit under 9000", dict(category="womens_suit"), (None, 9000, "PKR")),
    ("laptop bag for 15 inch under 12k", dict(category="bag"), (None, 12000, "PKR")),
    ("white shirt for men size L", dict(category="shirt", color="white", gender="men", size="L"), (None, None, "PKR")),
    ("boot cut jeans in blue", dict(category="trousers", color="blue"), (None, None, "PKR")),
    ("2026 collection kurta", dict(category="kurta"), (None, None, "PKR")),
    ("work shoes 40 eu under 100 dollars", dict(category="formal_shoes", size="40"), (None, 100, "USD")),
    ("something nice", dict(category=None, color=None, occasion=None), (None, None, "PKR")),
]


@pytest.mark.parametrize("q,want,budget", CASES)
def test_rule_parser(q, want, budget):
    it = rule_parse(q)
    assert {k: getattr(it, k) for k in want} == want
    assert (it.budget.min, it.budget.max, it.budget.currency) == budget


def test_context_priority_and_profile_never_becomes_a_hard_filter():
    it = apply_context(rule_parse("black shoes under 9000"), Filters(color="navy", budget_max=7000), Preferences(country="AE", shoe_size="42"))
    assert it.color == "navy" and it.budget.max == 7000
    assert it.country == "AE" and it.detected["country"] == "profile" and it.budget.currency == "AED"
    assert it.size == "42" and it.size_required is False and it.detected["size"] == "profile"


def test_one_question_at_a_time():
    it = rule_parse("I need something")
    assert clarify(it, set()).key == "category"
    it = apply_answer(it, "category", "formal_shoes")
    assert clarify(it, {"category"}).key == "budget"
    it = apply_answer(it, "budget", "5000-15000")
    assert clarify(it, {"category", "budget"}) is None
    assert clarify(rule_parse("leather bag under 5000"), set()) is None
    with pytest.raises(ValueError):
        apply_answer(it, "budget", "9000-10")


class FakeLLM:
    def __init__(self, out):
        self.out = out

    async def structured(self, task, user, schema, usage):
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


async def test_llm_result_and_fallback():
    out = LLMIntent(category="kurta", keywords=["Embroidered"], color=None, occasion="eid", season=None, style=None, gender=None, size=None,
                    budget_min=9000, budget_max=4000, currency=None, country=None, city=None, brand=None, match_mode=None)
    it, p = await parse("x y", Filters(), Preferences(), [], FakeLLM(out), Usage())
    assert p == "ai" and it.category == "kurta" and it.budget.min == 4000 and it.keywords == ["embroidered"]
    assert it.detected["country"] == "assumed"
    it, p = await parse("kurta under 5000", Filters(), Preferences(), [], FakeLLM(LLMError("down")), Usage())
    assert p == "rules_fallback" and it.category == "kurta" and it.budget.max == 5000
    assert isinstance(it, Intent)


def test_intent_dataset_does_not_regress():
    from evals.run_intent import rows, score
    data = rows()
    ok, total, wrong = score((q, w, apply_context(rule_parse(q), Filters(), Preferences())) for q, w in data)
    assert len(data) == 100 and ok.total() / total.total() >= .97, wrong


def test_typed_filters():
    def go(text="something nice", **k):
        return apply_context(rule_parse(text), Filters(**k), Preferences())
    belt = go("leather bag", custom_item="Belt", season="winter", brand="Ecco")
    assert (belt.category, belt.item, belt.season, belt.brand) == (None, "Belt", "winter", "Ecco")
    assert clarify(belt, set()).key == "budget"  # it does not ask for the category again
    assert go(custom_item="Shoe rack").item == "Shoe rack"
    loafers = go(custom_item="Loafers", custom_color="Teal", custom_style="Vintage")
    assert (loafers.category, loafers.item, loafers.color, loafers.style) == ("formal_shoes", None, "green", None)
    assert loafers.keywords[:3] == ["loafers", "teal", "vintage"]
    assert go("black shoes", custom_color="Multi").color is None
    assert go(custom_item="belt -site:pk (x)").item == "belt site pk x"
    assert go(custom_item="Belt", category="bag").category == "bag"
    assert go("winter jacket").season == "winter" and go("winter jacket").occasion is None
