"""Find recurring themes in real review texts. A theme needs at least two separate mentions."""
import re

THEMES = [  # (positive?, label, pattern)
    (True, "Comfortable", r"comfort(?:able|y)|cozy|easy to wear"),
    (True, "Durable", r"durable|long[- ]lasting|lasted|holds? up|sturdy|still (?:looks|like) new"),
    (True, "Good stitching and finish", r"(?:good|great|excellent|neat|even) (?:stitch|finish|craft|embroider)\w*|well[- ]made"),
    (True, "True to size", r"true to size|perfect fit|fits? (?:perfectly|well|great)"),
    (True, "Looks like the photos", r"(?:same|exactly) as (?:shown|pictured|the photos?)|matches the (?:photos?|picture)"),
    (True, "Good value", r"value for money|worth (?:it|the price|every)|good price"),
    (True, "Soft fabric", r"soft (?:fabric|material|leather)|fabric is (?:very )?soft"),
    (False, "Runs small", r"runs? small|too (?:small|tight)|size up|half a size"),
    (False, "Runs large", r"runs? large|too (?:big|loose)|size down"),
    (False, "Peels or wears out", r"peel(?:s|ed|ing)|wore out|worn out|fell apart|broke|cracked|tore"),
    (False, "Color fades", r"fad(?:es|ed|ing)|colou?r bleed"),
    (False, "Shrinks after washing", r"shr[iau]nk"),
    (False, "Uncomfortable at first", r"uncomfortable|stiff|hurts?|blister"),
    (False, "Weak stitching", r"(?:loose|poor|bad|weak) (?:stitch|thread)\w*|stitching (?:came|loosen)\w*"),
    (False, "Not as pictured", r"not (?:as|like) (?:shown|pictured|the photo)|different (?:from|than) (?:the )?(?:photo|picture)"),
    (False, "Warm in summer", r"too (?:warm|hot)|warm in summer"),
]
_T = [(p, label, re.compile(rx, re.I)) for p, label, rx in THEMES]
_NEG = re.compile(r"\b(?:not|never|isn't|wasn't|didn't|doesn't|no)\s+(?:\w+\s+){0,2}$", re.I)


def themes(reviews: list[str]) -> tuple[list[str], list[str]]:
    pos: list[tuple[int, str]] = []
    neg: list[tuple[int, str]] = []
    texts = list(dict.fromkeys(r.strip() for r in reviews if r.strip()))
    for is_pos, label, r in _T:
        n = sum(1 for t in texts if (m := r.search(t)) and not _NEG.search(t[:m.start()]))
        if n >= 2:
            (pos if is_pos else neg).append((n, f"{label} ({n} of {len(texts)} reviews on the page)"))
    return [t for _, t in sorted(pos, reverse=True)[:3]], [t for _, t in sorted(neg, reverse=True)[:3]]
