"""Fictional sample retailers for demos and tests. All domains use the reserved .example TLD.

Demo pages are real HTML documents. They go through the same extractor, normalizer, validator and
ranker as live pages, so only the retailers are fictional. The UI labels demo mode everywhere.
"""
import html
import json
import re
from dataclasses import dataclass, field

from app.core.errors import ProviderError
from app.services.extraction.fetcher import Page

DEMO_RETAILERS = {
    "qad": ("Qadam Footwear", "qadamfootwear.example", "PK"), "llh": ("Lahore Leather House", "lahoreleather.example", "PK"),
    "rang": ("Rang Bazaar", "rangbazaar.example", "PK"), "sit": ("Sitara Couture", "sitaracouture.example", "PK"),
    "urb": ("UrbanStep", "urbanstep.example", "PK"), "kbc": ("Karachi Bag Co.", "karachibags.example", "PK"),
    "meh": ("Mehfil Menswear", "mehfilmenswear.example", "PK"), "dsm": ("Desert Mall Online", "desertmall.example", "AE"),
    "gfs": ("Gulf Style", "gulfstyle.example", "AE"),
}
SAY = {
    "comfort": ["Very comfortable, wore them all day.", "Comfortable even after long hours."],
    "durable": ["Durable, lasted a full year of use.", "Still looks new, holds up well."],
    "stitch": ["Excellent finish and neat stitching.", "Well made, good stitching throughout."],
    "true": ["True to size for me.", "Perfect fit, ordered my normal size."],
    "photo": ["Same as shown in the pictures.", "Exactly as pictured."],
    "value": ["Worth the price.", "Great value for money."],
    "soft": ["Soft fabric, nice against the skin.", "The fabric is very soft."],
    "small": ["Runs small, order half a size up.", "A bit too tight, size up."],
    "peel": ["Upper started peeling after a few months.", "Sole wore out fast."],
    "fade": ["Color fades after a few washes.", "It faded a little."],
    "shrink": ["Shrinks after the first wash.", "Shrunk slightly when washed."],
    "stiff": ["Stiff for the first week.", "Gave me a blister at first, stiff leather."],
    "loose": ["Loose thread on the strap.", "Weak stitching near the handle."],
    "warm": ["Too warm for June.", "A bit too hot in summer."],
}
SHOE = ["39", "40", "41", "42", "43", "44", "45"]
TOP = ["S", "M", "L", "XL"]


@dataclass
class D:
    id: str
    title: str
    brand: str
    r: str
    price: float
    color: str | None
    desc: str
    material: str | None = None
    sizes: list[str] | None = None
    rating: tuple[float, int] | None = None
    says: list[str] = field(default_factory=list)
    av: str | None = "InStock"
    markup: str = "jsonld"  # jsonld | og | micro
    gtin: str | None = None
    sponsored: bool = False

    @property
    def url(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", self.title.lower()).strip("-")
        return f"https://{DEMO_RETAILERS[self.r][1]}/products/{slug}-{self.id}"

    @property
    def currency(self) -> str:
        return {"PK": "PKR", "AE": "AED"}[DEMO_RETAILERS[self.r][2]]


W, O_, P_, E_ = "Made for weddings.", "Suits the office.", "Great for parties.", "Ready for Eid."
CLEAN = "Care instructions: wipe clean with a dry cloth."
WASH = "Machine wash cold, do not bleach."
DEMO: list[D] = [
    D("p01", "Oxford cap-toe leather shoes for men", "Qadam", "qad", 18500, "Navy blue", f"Formal classic oxford. {W} {O_} {CLEAN}", "Genuine leather upper, rubber sole", SHOE[1:], (4.6, 212), ["comfort", "durable", "small"]),
    D("p02", "Classic navy derby shoes for men", "LLH Atelier", "llh", 22900, "Navy", f"Formal classic derby. {W} {P_} {CLEAN}", "Full-grain leather, hand-stitched leather sole", SHOE[:6], (4.8, 64), ["stitch", "durable", "stiff"]),
    D("p03", "Monk strap formal shoes for men", "Rang Basics", "rang", 12999, "Navy", f"Formal monk strap. {W} {P_}", "Synthetic (PU) leather", SHOE[1:6], (4.1, 390), ["value", "peel"]),
    D("p04", "Velvet loafers, midnight blue", "Sitara", "sit", 24500, "Midnight blue", f"Traditional formal loafers for men. {W}", "Velvet upper", SHOE[2:6], None, [], "PreOrder"),
    D("p05", "Brogue oxford shoes for men, black", "Qadam", "qad", 16800, "Black", f"Classic formal brogue. {O_} {W} {CLEAN}", "Genuine leather", SHOE, (4.5, 150), ["true", "comfort"], gtin="8964000100055"),
    D("p5b", "Brogue oxford shoes for men, black", "Qadam", "rang", 17500, "Black", f"Classic formal brogue. {O_} {W}", "Genuine leather", SHOE, (4.4, 31), [], gtin="8964000100055"),
    D("p06", "Premium wholecut oxford shoes", "LLH Atelier", "llh", 31000, "Navy", f"Formal shoes for men. {W} {CLEAN}", "Full-grain calf leather", SHOE[1:6], (4.9, 28), ["stitch"]),
    D("p07", "Formal slip-on shoes, navy", "Mehfil", "meh", 9500, None, f"Formal slip-on. {O_}", None, None, None, [], None, "og"),
    D("p08", "Chelsea boots, tan suede", "Rang Basics", "rang", 14500, "Tan", f"Casual boots for men. {P_}", "Suede", SHOE, (4.2, 88), ["comfort"]),
    D("p32", "Navy suede loafers for men", "Qadam", "qad", 15900, "Navy", f"Formal loafers. {W} {P_}", "Suede", SHOE[2:5], (4.4, 57), [], "OutOfStock"),
    D("p50", "Embellished block heels for women", "Sitara", "sit", 11200, "Gold", f"Formal heels. {W} {P_}", "Synthetic upper", ["36", "37", "38", "39", "40"], (4.4, 92), ["photo", "comfort"]),
    D("p09", "Navy leather oxford shoes", "Desert Line", "dsm", 289, "Navy", f"Formal shoes for men. {O_} {W} {CLEAN}", "Leather upper", SHOE, (4.4, 88), ["comfort"]),
    D("p10", "Formal loafer shoes, black", "Gulf Style", "gfs", 199, "Black", f"Formal loafers for men. {O_}", "Synthetic", SHOE[1:6], (4.0, 35)),
    D("p11", "Signature navy oxford shoes", "Qadam", "qad", 23000, "Navy", f"Formal shoes for men. {W}", "Genuine leather", SHOE, (4.3, 40), [], sponsored=True),
    D("p12", "Everyday knit running shoes", "UrbanStep", "urb", 7999, "White", f"Sporty shoes for running and casual wear. {WASH}", "Knit mesh upper, EVA sole", SHOE, (4.3, 510), ["comfort", "true"]),
    D("p13", "Court classic sneakers", "UrbanStep", "urb", 11500, "White with green trim", f"Classic casual sneakers. {CLEAN}", "Leather upper, rubber cupsole", SHOE, (4.6, 230), ["durable", "comfort"]),
    D("p14", "Retro trainers", "Rang Basics", "rang", 6499, "Grey", "Sporty trainers for sport and casual use.", "Synthetic", SHOE[1:6], (3.9, 120), ["small"]),
    D("p15", "Canvas low-top sneakers", "Rang Basics", "rang", 3999, "Navy", "Casual sneakers.", "Canvas", SHOE[:6], None, [], None, "micro"),
    D("p51", "Leather peshawari sandals for men", "LLH Atelier", "llh", 6900, "Brown", f"Traditional sandals. {E_}", "Genuine leather", SHOE, (4.6, 143), ["comfort", "durable"]),
    D("p16", "Embroidered cotton kurta for men", "Mehfil", "meh", 6500, "Off-white", f"Traditional kurta. {E_} {W} {WASH}", "Cotton", TOP, (4.5, 98), ["stitch", "shrink"]),
    D("p17", "Wash and wear shalwar kameez for men", "Mehfil", "meh", 5200, "Navy blue", f"Traditional classic suit. {E_} {O_} {WASH}", "Wash & wear poly-viscose", [*TOP, "XXL"], (4.2, 310), ["value", "warm"]),
    D("p18", "Silk blend kurta for men, maroon", "Sitara", "sit", 12800, "Maroon", f"Traditional kurta. {W} {E_} Dry clean only.", "Silk blend", TOP[1:], (4.7, 45), ["photo", "stitch"]),
    D("p19", "Linen kurta for men", "Rang Basics", "rang", 4900, "Sky blue", f"Casual kurta. {E_}", None, TOP[:3], None, [], "InStock", "og"),
    D("p20", "3-piece printed lawn suit, unstitched", "Sitara", "sit", 8950, "Pink print", f"Traditional women's suit. {E_} Casual days too. {WASH}", "Lawn cotton", None, (4.6, 402), ["photo", "soft"]),
    D("p21", "Embroidered chiffon 3-piece suit", "Sitara", "sit", 19500, "Emerald green", f"Formal traditional women's suit. {W} {P_} Dry clean only.", "Chiffon", TOP[:3], (4.8, 77), ["photo", "stitch"]),
    D("p22", "Khaddar 2-piece suit for women", "Rang Basics", "rang", 5600, "Mustard", "Casual winter suit.", "Khaddar", TOP[:3], (4.0, 150), ["fade"]),
    D("p23", "Navy embroidered lawn 3-piece", "Rang Basics", "rang", 7450, "Navy", f"Traditional women's suit. {E_}", "Lawn", None, (4.3, 205), ["value"]),
    D("p24", "Leather tote bag, tan", "KBC", "kbc", 14900, "Tan", f"Classic minimal tote. {O_} {CLEAN}", "Genuine leather", None, (4.5, 130), ["durable", "stitch"]),
    D("p25", "Structured clutch, gold", "Sitara", "sit", 6800, "Gold", f"Formal clutch for women. {W} {P_}", "Synthetic", None, (4.2, 60), ["photo", "loose"]),
    D("p26", "Laptop messenger bag", "KBC", "kbc", 9999, "Black", f"Classic minimal bag. Fits a 15-inch laptop. {O_} {CLEAN}", "Canvas with leather trims", None, (4.4, 210), ["durable"]),
    D("p33", "Leather laptop bag", "LLH Atelier", "llh", 11800, "Brown", f"Classic laptop bag. {O_} {CLEAN}", "Genuine leather", None, (4.7, 39), ["stitch", "durable"]),
    D("p27", "Mini crossbody bag", "Rang Basics", "rang", 3499, "Navy", "Casual crossbody for women.", "PU", None, (3.8, 95), ["loose"]),
    D("p28", "Leather crossbody bag", "Gulf Style", "gfs", 349, "Black", f"Minimal casual bag. {O_} {CLEAN}", "Leather", None, (4.6, 51), ["durable"]),
    D("p29", "Minimal steel watch", "Rang Basics", "rang", 11999, "Silver", f"Minimal watch. {O_} {P_}", "Stainless steel case and mesh strap", None, (4.4, 180), ["durable"]),
    D("p30", "Classic leather strap watch", "Mehfil", "meh", 8500, "Brown", f"Classic casual watch. {O_}", "Leather strap, alloy case", None, (4.1, 75), ["peel"]),
    D("p31", "Chronograph watch, navy dial", "LLH Atelier", "llh", 17500, "Navy", f"Classic watch. {O_} {P_} {CLEAN}", "Stainless steel", None, (4.5, 66), ["photo"]),
    D("p40", "Oxford cotton shirt for men, white", "Mehfil", "meh", 4200, "White", f"Formal classic shirt. {O_} {WASH}", "100% cotton", TOP, (4.5, 188), ["soft", "true"]),
    D("p41", "Slim fit dress shirt for men, blue", "Rang Basics", "rang", 2990, "Blue", f"Formal shirt. {O_}", "Cotton polyester blend", TOP, (4.0, 240), ["value", "shrink"]),
    D("p42", "Pique polo t-shirt for men", "UrbanStep", "urb", 2650, "Navy", f"Casual polo. {WASH}", "Cotton pique", TOP, (4.4, 320), ["comfort", "soft"]),
    D("p43", "Graphic t-shirt, black", "Rang Basics", "rang", 1490, "Black", "Casual tee.", "Cotton jersey", TOP, (3.9, 77), ["fade"]),
    D("p44", "Quilted puffer jacket for men", "UrbanStep", "urb", 12500, "Black", f"Casual winter jacket. {WASH}", "Polyester shell", TOP, (4.5, 141), ["comfort", "durable"]),
    D("p45", "Wool blend coat for women", "Sitara", "sit", 18900, "Beige", f"Classic winter coat. {O_} Dry clean only.", "Wool blend", TOP[:3], (4.6, 36), ["photo"]),
    D("p46", "Straight fit denim jeans for men", "UrbanStep", "urb", 5400, "Blue", f"Casual jeans. {WASH}", "Denim cotton", ["30", "32", "34", "36"], (4.4, 270), ["durable", "true"]),
    D("p47", "Printed maxi dress for women", "Sitara", "sit", 7900, "Red", f"Casual dress. {P_}", "Viscose", TOP[:3], (4.2, 64), ["photo"]),
]
BY_URL = {d.url: d for d in DEMO}


def page_html(d: D) -> str:
    e = html.escape
    revs = [t for s in d.says for t in SAY[s]]
    ld = {"@context": "https://schema.org", "@type": "Product", "name": d.title, "brand": {"@type": "Brand", "name": d.brand},
          "sku": d.id.upper(), "description": d.desc,
          "offers": {"@type": "Offer", "price": f"{d.price:.2f}", "priceCurrency": d.currency, "url": d.url}}
    if d.av:
        ld["offers"]["availability"] = f"https://schema.org/{d.av}"
    for k, v in (("material", d.material), ("color", d.color), ("size", d.sizes), ("gtin13", d.gtin)):
        if v:
            ld[k] = v
    if d.rating:
        ld["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": d.rating[0], "reviewCount": d.rating[1], "bestRating": 5}
    if revs:
        ld["review"] = [{"@type": "Review", "reviewBody": t} for t in revs]
    head = ""
    if d.markup == "jsonld":
        head = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    elif d.markup == "og":
        head = (f'<meta property="og:type" content="product"><meta property="og:title" content="{e(d.title)}">'
                f'<meta property="product:price:amount" content="{d.price:.2f}"><meta property="product:price:currency" content="{d.currency}">'
                f'<meta property="product:brand" content="{e(d.brand)}"><meta property="og:description" content="{e(d.desc)}">')
        if d.av:
            head += f'<meta property="product:availability" content="{d.av}">'
    micro = (f'<span itemprop="price" content="{d.price:.2f}">Rs. {d.price:,.0f}</span><meta itemprop="priceCurrency" content="{d.currency}">'
             if d.markup == "micro" else f"<p>{d.currency} {d.price:,.0f}</p>")
    spec = "".join(f"<li>{k}: {e(v)}</li>" for k, v in (("Material", d.material), ("Color", d.color)) if v)
    opts = f'<label for="size">Size</label><select id="size" name="Size">{"".join(f"<option>{s}</option>" for s in d.sizes)}</select>' if d.sizes else ""
    return (f"<!doctype html><html><head><title>{e(d.title)}</title>{head}</head><body><h1>{e(d.title)}</h1>{micro}{opts}"
            f"<p>{e(d.desc)}</p><ul>{spec}</ul></body></html>")


class DemoFetcher:
    async def fetch(self, url: str) -> Page:
        d = BY_URL.get(url)
        if d:
            return Page(url, 200, page_html(d))
        if "/collections/" in url:
            return Page(url, 200, "<html><body><h1>All products</h1><p>120 items</p></body></html>")
        raise ProviderError("provider_timeout", url)
