import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.runtime import PRESETS
from app.schemas import Budget, Intent
from app.services.explain import supported
from app.services.fx import DEFAULT
from app.services.ranking import Item, hard_filter, rank, refine, refine_mode

NOW = datetime(2026, 12, 31, tzinfo=UTC)
SRC = {f: "jsonld" for f in ("price", "availability", "material", "color", "rating", "sizes")}
CONF = dict.fromkeys(SRC, .97)
IT = Intent(category="formal_shoes", color="navy", occasion="wedding", size="42", budget=Budget(max=25000))


def item(i="a", **k):
    d = dict(id=i, title=f"Shoe {i}", brand="B", category="formal_shoes", retailer="R", url=f"https://r.example/{i}", price=Decimal(18000), currency="PKR",
             availability="in_stock", checked_at=NOW, color="Navy", color_family="navy", material="Leather", material_key="leather", sizes=["41", "42"],
             rating=(4.6, 5, 200), occasions=["wedding"], styles=["formal"], care=True, positives=["Comfortable"], sources=SRC, source_conf=CONF)
    return Item(**{**d, **k})


def go(items, it=IT, w="balanced"):
    return rank(items, it, PRESETS[w], DEFAULT, NOW, 90)


def test_hard_filters():
    code = lambda x, it=IT: (hard_filter(x, it, DEFAULT) or (None,))[0]  # noqa: E731
    assert code(item()) is None
    assert code(item(price=Decimal(25001))) == "budget"
    assert code(item(availability="out_of_stock")) == "stock"
    assert code(item(sizes=["39"])) == "size" and code(item(sizes=None)) is None
    assert code(item(price=None)) == "price_unknown"
    assert code(item(gender="women"), IT.model_copy(update={"gender": "men"})) == "gender"
    assert code(item(price=Decimal(400), currency="AED")) == "budget"


def test_same_input_same_order():
    xs = [item(str(i), price=Decimal(9000 + i * 1700), rating=(3.5 + i / 10, 5, 10 * i + 1)) for i in range(9)]
    want = [r.item.id for r in go(xs)]
    for _ in range(5):
        random.shuffle(xs)
        assert [r.item.id for r in go(xs)] == want


def test_missing_data_lowers_confidence_not_score_to_zero():
    r = {x.item.id: x for x in go([item("full"), item("thin", material=None, material_key=None, rating=None, positives=[], care=False, color_family=None, sizes=None)])}
    assert r["thin"].quality is None and r["thin"].quality_eff == 50 and r["thin"].match > 50
    assert r["full"].confidence == "High" and r["thin"].confidence == "Low"
    assert not {"Best Match", "Best Value", "Best Budget"} & set(r["thin"].labels)
    assert any("Material not stated" in w.text for w in r["thin"].why_not)


def test_many_reviews_do_not_mean_quality_and_few_do_not_dominate():
    r = {x.item.id: x for x in go([item("two", rating=(5, 5, 2)), item("many", rating=(4.6, 5, 300)), item("bad", rating=(3.0, 5, 5000))])}
    assert r["many"].quality > r["two"].quality > r["bad"].quality


def test_stale_and_ai_read_values_are_never_high_confidence():
    old = go([item(checked_at=NOW - timedelta(hours=5))])[0]
    ai = go([item(sources={**SRC, "material": "llm"}, source_conf={**CONF, "material": .5})])[0]
    assert old.confidence == "Medium" and ai.confidence == "Medium" and "read by AI" in ai.confidence_reason


def test_priority_changes_order_and_single_result_has_no_value_score():
    xs = [item("cheap", price=Decimal(6000), material_key="pu", rating=(3.9, 5, 100)), item("fine", price=Decimal(24000), material_key="full_grain_leather", rating=(4.9, 5, 100))]
    assert go(xs, w="value")[0].item.id == "cheap" and go(xs, w="quality")[0].item.id == "fine"
    assert go(xs[:1])[0].value is None


def test_refine_modes():
    rows = go([item("base"), item("cheap", price=Decimal(9000)), item("better", material_key="full_grain_leather", rating=(4.9, 5, 900), positives=["a", "b"])])
    assert [r.item.id for r in refine(rows, "base", "cheaper")] == ["cheap"]
    assert [r.item.id for r in refine(rows, "base", "better")] == ["better"]
    assert refine_mode("something cheaper please") == "cheaper" and refine_mode("sasta") == "cheaper" and refine_mode("hello") is None


def test_reasons_carry_their_source():
    r = go([item()])[0]
    assert all(w.source_url for w in r.why if w.field) and any(w.field == "color" for w in r.why)


def test_ai_summary_checks():
    facts = '{"price": "PKR 18500.00", "rank": 1}'
    assert supported("Costs PKR 18,500 and fits the request.", facts)
    assert not supported("Rated 4.9 by many buyers here.", facts)
    assert not supported("The best product with a guarantee.", facts)
    assert replace(item(), id="z").id == "z"


def test_own_item_and_season():
    it = Intent(item="Leather belt", season="winter")
    assert hard_filter(item(title="Brown Belts for Men", category=None), it, DEFAULT) is None
    assert hard_filter(item(title="Brown Shoes", category=None), it, DEFAULT)[0] == "category"
