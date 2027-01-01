"""Shared vocabulary: maps free text (queries and product pages) to fixed families.

One place for synonyms means the parser, normalizer and ranker always agree.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    noun: str
    synonyms: tuple[str, ...]
    pattern: str
    sizes: str | None = None  # "shoe" | "clothing"


# Order matters: the more specific pattern comes first.
CATEGORIES: dict[str, Category] = {c.key: c for c in [
    Category("sneakers", "Sneakers", "sneakers", ("trainers", "running shoes"),
             r"sneakers?|trainers?|running shoes?|joggers? shoes?|runners?|sports? shoes?", "shoe"),
    Category("sandals", "Sandals and slippers", "sandals", ("slippers", "chappal"),
             r"sandals?|slippers?|chappals?|slides?|flip[- ]?flops?|khussa|peshawari", "shoe"),
    Category("formal_shoes", "Formal shoes", "formal shoes", ("oxford dress shoes", "derby shoes"),
             r"formal shoes?|dress shoes?|shoes?|joot[aey]+|jut[aey]+|oxfords?|derby|derbies|loafers?|brogues?"
             r"|monk[- ]?straps?|chelsea|boots?(?![- ]?(?:cut|leg))|moccasins?|heels?|pumps?", "shoe"),
    Category("womens_suit", "Women's suits", "women's suit", ("3 piece unstitched suit", "lawn suit"),
             r"lawn|chiffon|khaddar suit|unstitched|\d ?-?(?:piece|pc|pcs)|dupatta|jora|ladies suit"
             r"|wom[ae]n'?s? (?:\w+ ){0,2}suits?", "clothing"),
    Category("kurta", "Kurta and shalwar kameez", "kurta", ("shalwar kameez",),
             r"kurt[aiy]+s?|shalwar kameez|kameez shalwar|kameez|shalwar|sherwani|waistcoat", "clothing"),
    Category("bag", "Bags", "bag", ("handbag",),
             r"(?:hand|cross|shoulder|laptop|messenger|tote)?[- ]?bags?|tote|clutch(?:es)?|purse|crossbody"
             r"|messenger|satchel|backpack|briefcase|batwa", None),
    Category("watch", "Watches", "watch", ("wrist watch",), r"(?:wrist)?watch(?:es)?|ghari|ghadi|chronograph", None),
    Category("jacket", "Jackets and coats", "jacket", ("coat", "hoodie"),
             r"jackets?|coats?|blazers?|hoodies?|sweaters?|cardigans?|sweatshirts?|puffer", "clothing"),
    Category("tshirt", "T-shirts and polos", "t-shirt", ("tee", "polo shirt"), r"t-?\s?shirts?|tees?|polos?", "clothing"),
    Category("shirt", "Shirts", "shirt", ("button down shirt",), r"shirts?|blouses?", "clothing"),
    Category("trousers", "Trousers and jeans", "trousers", ("pants", "jeans"),
             r"trousers?|pants?|jeans|chinos?|denims?|tights|leggings?", "clothing"),
    Category("dress", "Dresses", "dress", ("gown", "maxi dress"), r"dress(?:es)?|gowns?|maxi|frocks?|abayas?", "clothing"),
]}
ANY_SHOE = {"formal_shoes", "sneakers", "sandals"}

COLORS: dict[str, tuple[str, str]] = {  # key: (label, pattern)
    "navy": ("navy blue", r"navy(?: blue)?|midnight(?: blue)?|dark blue"),
    "offwhite": ("off-white", r"off[- ]?white|cream|ivory|ecru"),
    "white": ("white", r"white|safaid|sufaid|safed"),
    "black": ("black", r"black|kaa?l[aie]|kaali|jet"),
    "tan": ("tan", r"tan|camel|cognac|mustard tan"),
    "beige": ("beige", r"beige|sand|khaki|skin|nude|fawn"),
    "brown": ("brown", r"brown|bhoora|bhura|chocolate|coffee|mocha"),
    "maroon": ("maroon", r"maroon|burgundy|wine|plum"),
    "red": ("red", r"red|laal|crimson|rust"),
    "pink": ("pink", r"pink|gulabi|rose|peach|coral|fuchsia"),
    "purple": ("purple", r"purple|lilac|lavender|mauve|violet|jamni"),
    "green": ("green", r"green|emerald|hara|hari|olive|sage|mint|teal"),
    "grey": ("grey", r"gr[ae]y|charcoal|slate"),
    "silver": ("silver", r"silver"),
    "gold": ("gold", r"gold(?:en)?|sunehr[ai]"),
    "yellow": ("yellow", r"yellow|mustard|peel[ai]|lemon"),
    "blue": ("blue", r"(?:sky |light |royal |ice )?blue|neel[ai]|aqua|turquoise|indigo"),
}
RELATED_COLORS = {
    "navy": {"blue"}, "blue": {"navy"}, "white": {"offwhite"}, "offwhite": {"white", "beige"},
    "tan": {"brown", "beige"}, "brown": {"tan"}, "beige": {"tan", "offwhite"}, "silver": {"grey"},
    "grey": {"silver"}, "gold": {"yellow"}, "yellow": {"gold"}, "maroon": {"red"}, "red": {"maroon"},
    "pink": {"purple"}, "purple": {"pink"},
}
OCCASIONS: dict[str, tuple[str, str]] = {
    "wedding": ("weddings", r"shaa?di|weddings?|bara+t|walima|valima|mehndi|nikah|bridal|festive"),
    "eid": ("Eid", r"eid"),
    "office": ("office", r"office|work ?wear|(?:for|to) work|job|interviews?|business|professional"),
    "party": ("parties", r"part(?:y|ies)|dinner|function|evening wear|cocktail"),
    "sport": ("sport", r"gym|sports?|running|jogging|workout|training|athletic"),
    "winter": ("winter", r"winter|sardi|sardiyon"),
    "casual": ("everyday wear", r"casual|rozana|daily|every ?day"),
}
SEASONS: dict[str, tuple[str, str]] = {
    "summer": ("Summer", r"summers?|garmi(?:yon|yan|on)?"),
    "winter": ("Winter", r"winters?|sardi(?:yon|yan|on)?"),
    "spring": ("Spring", r"spring|bahaa?r"),
    "autumn": ("Autumn", r"autumn|fall (?:collection|season|wear)|khizaa?n"),
}
SIZES = {"shoe": [str(n) for n in range(36, 47)], "clothing": ["XS", "S", "M", "L", "XL", "XXL"]}
# Well-known brands to pick from. Names found on product pages are not used: shops often put a slogan or a supplier there.
BRANDS: dict[str, tuple[str, ...]] = {
    "shoe": ("Bata", "Servis", "Borjan", "Stylo", "Hush Puppies", "Ndure", "Metro Shoes", "Urbansole", "Unze London", "Nike", "Adidas", "Puma",
             "Skechers", "Aldo", "Clarks"),
    "clothing": ("Khaadi", "Gul Ahmed", "Sapphire", "Junaid Jamshed", "Nishat Linen", "Alkaram Studio", "Limelight", "Outfitters", "Breakout",
                 "Bonanza Satrangi", "Edenrobe", "Diners", "Cambridge", "Maria B", "Nike", "Adidas", "Puma", "Zara", "H&M", "Levi's"),
    "bag": ("Borjan", "Stylo", "Hush Puppies", "Charles & Keith", "Aldo", "Gucci", "Michael Kors"),
    "watch": ("Casio", "Citizen", "Seiko", "Titan", "Fossil", "Tissot", "Rolex"),
}
STYLES: dict[str, str] = {
    "formal": r"formal|dressy", "classic": r"classic|timeless", "casual": r"casual",
    "minimal": r"minimal(?:ist)?", "traditional": r"traditional|ethnic|desi|embroider(?:ed|y)", "sporty": r"sporty|athletic",
}
# key: (pattern, durability prior 0-1). A starting point to tune on the benchmark, not a lab result.
MATERIALS: dict[str, tuple[str, float]] = {
    "full_grain_leather": (r"full[- ]?grain", .95),
    "pu": (r"\bpu\b|polyurethane|faux leather|vegan leather|artificial leather|synthetic leather|rexine|leatherette", .40),
    "leather": (r"leather", .86),
    "suede": (r"suede|nubuck", .78),
    "velvet": (r"velvet", .60),
    "steel": (r"stainless|steel", .86),
    "silk": (r"\b(?:raw )?silk\b", .82),
    "linen": (r"linen", .78),
    "lawn": (r"\blawn\b|cambric", .72),
    "khaddar": (r"khaddar|karandi", .68),
    "wool": (r"\bwool|cashmere", .84),
    "denim": (r"denim", .82),
    "cotton_blend": (r"(?:cotton|poly)[- ]?(?:blend|poly(?:ester)?|cotton|viscose)|wash (?:&|and) wear", .64),
    "cotton": (r"cotton|jersey|pima", .76),
    "chiffon": (r"chiffon|organza|\bnet\b", .66),
    "canvas": (r"canvas", .62),
    "knit": (r"knit|mesh", .68),
    "viscose": (r"viscose|rayon|modal", .58),
    "synthetic": (r"synthetic|polyester|nylon|acrylic|\bpvc\b|\beva\b|\btpr\b", .45),
}
GENDERS = {
    "women": r"wom[ae]n'?s?|lad(?:y|ies)|girls?|female|her\b|khawateen|begum|wife|bridal",
    "men": r"m[ae]n'?s?|gents?|male|boys?|his\b|mardana|husband",
}
CARE = r"(?:machine|hand) wash|dry[- ]?clean|do not (?:bleach|wash|tumble)|iron (?:up|on|at|low)|wash (?:cold|separately)|wipe (?:clean|with)|care instructions?"


def rx(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])(?:{pattern})(?![\w-])", re.I)


_CAT = [(k, rx(c.pattern)) for k, c in CATEGORIES.items()]
_COL = [(k, rx(p)) for k, (_, p) in COLORS.items()]
_OCC = [(k, rx(p)) for k, (_, p) in OCCASIONS.items()]
_SEA = [(k, rx(p)) for k, (_, p) in SEASONS.items()]
_STY = [(k, rx(p)) for k, p in STYLES.items()]
_MAT = [(k, re.compile(p, re.I)) for k, (p, _) in MATERIALS.items()]
_GEN = [(k, rx(p)) for k, p in GENDERS.items()]
_CARE = re.compile(CARE, re.I)


def _first(table, text: str) -> str | None:
    return next((k for k, r in table if r.search(text)), None)


def find_category(text: str) -> str | None:
    return _first(_CAT, text)


def find_color(text: str) -> str | None:
    """Earliest color in the text, so 'white with green trim' is white."""
    hits = [(m.start(), -len(m.group()), k) for k, r in _COL if (m := r.search(text))]
    return min(hits)[2] if hits else None


def find_occasions(text: str) -> list[str]:
    return [k for k, r in _OCC if r.search(text)]


def find_seasons(text: str) -> list[str]:
    return [k for k, r in _SEA if r.search(text)]


def group_of(category: str) -> str:
    return CATEGORIES[category].sizes or category


def find_styles(text: str) -> list[str]:
    return [k for k, r in _STY if r.search(text)]


def find_material(text: str) -> str | None:
    return _first(_MAT, text)


def find_gender(text: str) -> str | None:
    found = {k for k, r in _GEN if r.search(text)}
    return found.pop() if len(found) == 1 else None


def find_care(text: str) -> str | None:
    m = _CARE.search(text)
    if not m:
        return None
    # The sentence around the match, cut to a readable length.
    start = max(text.rfind(c, 0, m.start()) for c in ".!?\n;") + 1
    start = max(start, text.find(" ", m.start() - 60) if m.start() > 60 else 0)
    end = min((i for c in ".!?\n;" if (i := text.find(c, m.end())) >= 0), default=len(text))
    return text[start:min(end, m.end() + 80)].strip()


STOP = set("something anything a an the for in on of to with under up and or i need want good best new nice some my me is it from at by "
           "ke ka ki ko mein main tak liye chahiye chahye mujhe mujhay aur se pkr rs aed usd size".split())


def tokens(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP or len(w) < 2:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out
