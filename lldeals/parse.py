"""Parse Leland Little "Lot Details" lines into structured bottle records.

Only the Lot Details text (the item `description` field) is used -- never the
lot title or images.

A typical line:
    Vintage 1992, Meursault, Hospices de Beaune, Premier Cru, Genevrieres,
    Cuvee Baudot, Louis Jadot, 3-1.5cm, 2-2cm, 2-2.5cm, 1-3cm, 4lbsl, 3snl,
    4sdc, 1spc, 4scc (8 750 ml)

Structure: <Vintage YYYY | NV>, <wine identity parts...>, <condition parts...> (<qty> <size>)
Condition parts trail the identity parts, so we peel them off from the right.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# Leland Little Alcohol Terms Index (LL-Alcohol-Terms-Index 2025.pdf)
# ---------------------------------------------------------------------------
FILL_LEVELS = {  # Bordeaux-shaped bottles, best -> worst
    "n": "into neck", "in": "into neck", "into neck": "into neck",
    "bn": "base neck", "ts": "top shoulder", "vts": "very top shoulder",
    "vhs": "very high shoulder", "hs": "high shoulder",
    "htms": "high to mid shoulder", "ms": "mid shoulder", "ls": "low shoulder",
    "bs": "below shoulder",
}
FILL_RISK = {  # 0 none, 1 minor, 2 moderate, 3 high, 4 severe
    "into neck": 0, "base neck": 0, "very top shoulder": 0, "top shoulder": 0,
    "very high shoulder": 1, "high shoulder": 2, "high to mid shoulder": 3,
    "mid shoulder": 3, "low shoulder": 4, "below shoulder": 4,
}
LABEL_CODES = {
    "bsl": "bin soiled label", "tal": "tattered label", "gsl": "glue stained label",
    "tl": "torn label", "wasl": "water stained label", "tsl": "tissue stained label",
    "wisl": "wine stained label", "wl": "writing on label", "fl": "faded label",
    "wrl": "wrinkled label", "ll": "loose label", "stl": "stained label",
    "nl": "nicked label", "nol": "no label", "scl": "scuffed label",
}
CAPSULE_CORK_CODES = {
    "cc": "corroded capsule", "dc": "depressed cork", "crc": "cracked capsule",
    "sdc": "slightly depressed cork", "cuc": "cut capsule", "pc": "protruding cork",
    "nc": "nicked capsule", "spc": "slightly protruding cork", "noc": "no capsule",
    "sos": "signs of seepage", "wc": "wrinkled capsule", "ssos": "slight signs of seepage",
    "wxc": "waxed capsule", "scc": "slightly corroded capsule", "snc": "slightly nicked capsule",
}
CONTAINER_CODES = {"owc": "original wooden case", "ocb": "original cardboard box"}
PREFIXES = {"l": "lightly", "h": "heavily", "s": "slightly", "v": "very"}
# Codes that signal real storage/heat risk rather than cosmetics.
SERIOUS_CORK = {"sos", "ssos", "pc", "dc"}

_ALL_CODES = set(LABEL_CODES) | set(CAPSULE_CORK_CODES) | set(CONTAINER_CODES)
_code_re = re.compile(r"^(\d+)?\s*([lhsv]{0,2})(%s)$" % "|".join(sorted(_ALL_CODES, key=len, reverse=True)), re.I)
_fill_re = re.compile(r"^(\d+)?\s*(into neck|in|n|bn|vts|ts|vhs|hs|htms|ms|ls|bs)(?:\s+or\s+better)?$", re.I)
_cm_re = re.compile(r"^(?:(\d+)\s*-\s*)?(\d+(?:\.\d+)?)\s*cm(?:\s+or\s+better)?$", re.I)
# Whole words only: "Truchot-Martin", "Antinori" or "Fiddleneck" must not look like condition text.
_COND_WORDS = re.compile(
    r"\b(necks?|shoulders?|labels?|capsules?|corks?|tissues?|foil|fills?|box(?:es)?|case|cases|crates?|"
    r"seep\w*|stain\w*|wax\w*|torn|levels?|missing|signed|inscribed|damage\w*|sealed|ullage|sediment|"
    r"cloudy|haz[ey]\w*|bottling|bottled|bottlers?|importers?|decanter|stopper|gift|tin can|original tin|"
    r"tube|handwriting|scuff\w*|or better)\b", re.I)

SIZE_WORDS_ML = {  # spirits / US-style sizes
    "4/5 quart": 757, "4/5 qt": 757, "quart": 946, "4/5 pint": 378, "pint": 473,
    "1/2 pint": 237, "half pint": 237, "1/10 pint": 47, "gallon": 3785, "1/2 gallon": 1893,
}

_line_re = re.compile(r"^(?:Vintage\s+(\d{4})|(NV))\s*,\s*(.*)\(([^()]*)\)\s*\.?\s*$", re.I | re.S)
_score_re = re.compile(r'^\s*".*"\s*\(\s*(\d+(?:\+)?)\s*pts?\s*([A-Za-z/]+)\s*\)\s*$', re.S)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_size(spec: str):
    """'6 750 ml' -> (6, 750); '1 1.5 L' -> (1, 1500); '1 4/5 Quart' -> (1, 757)."""
    spec = spec.strip()
    m = re.match(r"^(\d+)\s*(.*)$", spec)
    if not m:
        return None, None
    qty, rest = int(m.group(1)), m.group(2).strip().lower()
    if not rest:
        return qty, None  # catalog omitted the size, e.g. "(6 )"
    m2 = re.match(r"^([\d.]+)\s*(ml|l|cl)$", rest)
    if m2:
        v, u = float(m2.group(1)), m2.group(2)
        return qty, int(round(v * {"ml": 1, "l": 1000, "cl": 10}[u]))
    for k, v in sorted(SIZE_WORDS_ML.items(), key=lambda kv: -len(kv[0])):
        if rest == k or rest.startswith(k):
            return qty, v
    return qty, None


@dataclass
class Bottle:
    lot: int
    line_no: int
    vintage: str
    wine: str               # identity as catalogued (no condition text)
    qty: int
    size_ml: int | None
    btl_equiv: float        # qty * size / 750
    condition_raw: str
    fills: list = field(default_factory=list)       # [(count, level)]
    ullage_cm: list = field(default_factory=list)   # [(count, cm)]
    codes: list = field(default_factory=list)       # [(count, code, meaning)]
    other_notes: list = field(default_factory=list)
    scores: list = field(default_factory=list)      # e.g. ['RPWA 100']
    risk: int = 0
    risk_notes: list = field(default_factory=list)
    size_assumed: bool = False
    key: str = ""           # dedupe key for pricing

    def to_dict(self):
        return asdict(self)


def _is_condition_part(p: str) -> bool:
    p = p.strip()
    if not p:
        return True
    if _cm_re.match(p) or _fill_re.match(p) or _code_re.match(p):
        return True
    if re.match(r"^\d+\s*-\s*\d", p):
        return True
    if re.match(r"^\d+(\.\d+)?\s*%$", p):  # ABV on spirits lines
        return True
    return bool(_COND_WORDS.search(p))


def _parse_condition(parts: list[str], qty: int, b: Bottle):
    for p in parts:
        p0 = p.strip()
        m = _cm_re.match(p0)
        if m:
            b.ullage_cm.append((int(m.group(1)) if m.group(1) else qty, float(m.group(2))))
            continue
        m = _fill_re.match(p0)
        if m:
            lvl = FILL_LEVELS[m.group(2).lower()]
            b.fills.append((int(m.group(1)) if m.group(1) else qty, lvl))
            continue
        m = _code_re.match(p0)
        if m:
            n = int(m.group(1)) if m.group(1) else qty
            pre, code = m.group(2).lower(), m.group(3).lower()
            meaning = {**LABEL_CODES, **CAPSULE_CORK_CODES, **CONTAINER_CODES}[code]
            if pre:
                meaning = " ".join(PREFIXES.get(c, c) for c in pre) + " " + meaning
            b.codes.append((n, code, meaning))
            continue
        # e.g. "6 into neck" handled above; "1 into neck, 1bn" handled; others are free text
        m = re.match(r"^(\d+)\s+(into neck)$", p0, re.I)
        if m:
            b.fills.append((int(m.group(1)), "into neck"))
            continue
        b.other_notes.append(p0)


def _assess_risk(b: Bottle, year_now: int = 2026):
    age = (year_now - int(b.vintage)) if b.vintage.isdigit() else None
    risk, notes = 0, []
    for n, lvl in b.fills:
        r = FILL_RISK.get(lvl, 0)
        if lvl == "high shoulder" and age is not None and age >= 25:
            r = 1  # "usually not a problem for wines in excess of 20 years"
        if lvl in ("mid shoulder", "high to mid shoulder") and age is not None and age >= 35:
            r = max(2, r - 1)
        if r:
            notes.append(f"{n}x {lvl}")
        risk = max(risk, r)
    for n, cm in b.ullage_cm:
        if cm > 7.5:
            r = 4
        elif cm > 5:
            r = 3 if (age is None or age < 15) else 2
        elif cm > 3:
            r = 2 if (age is None or age < 10) else 1
        else:
            r = 0
        if r:
            notes.append(f"{n}x {cm:g}cm ullage")
        risk = max(risk, r)
    for n, code, meaning in b.codes:
        if code in SERIOUS_CORK:
            slight = meaning.startswith("slightly") or code == "ssos"
            # seepage / protruding cork can mean heat exposure; depressed cork is milder
            sev = {"sos": 3, "ssos": 2, "pc": 3, "dc": 2}[code]
            if slight:
                sev = max(1, sev - 1)
            notes.append(f"{n}x {meaning}")
            risk = max(risk, sev)
    for t in b.other_notes:
        if re.search(r"seep|cloudy|haz|sediment in neck|leak|cracked", t, re.I):
            notes.append(t)
            risk = max(risk, 2)
    b.risk, b.risk_notes = risk, notes


def wine_key(vintage: str, wine: str, size_ml: int | None) -> str:
    return f"{vintage}|{norm(wine)}|{size_ml or 750}"


def parse_line(line: str, lot: int, line_no: int) -> Bottle | None:
    m = _line_re.match(line.strip())
    if not m:
        return None
    vintage = m.group(1) or "NV"
    body, spec = m.group(3), m.group(4)
    qty, size_ml = parse_size(spec)
    if qty is None:
        return None
    parts = [p.strip() for p in body.split(",")]
    parts = [p for p in parts if p]
    cond = []
    while len(parts) > 1 and _is_condition_part(parts[-1]):
        cond.insert(0, parts.pop())
    wine = ", ".join(parts)
    size_assumed = size_ml is None
    size = size_ml or 750
    b = Bottle(lot=lot, line_no=line_no, vintage=vintage, wine=wine, qty=qty, size_ml=size,
               btl_equiv=round(qty * size / 750, 3), condition_raw=", ".join(cond),
               size_assumed=size_assumed)
    _parse_condition(cond, qty, b)
    _assess_risk(b)
    b.key = wine_key(vintage, wine, size)
    return b


def split_description(desc: str) -> list[str]:
    """Description arrives as HTML-ish text; normalise to one entry per line."""
    desc = re.sub(r"<br\s*/?>", "\n", desc, flags=re.I)
    desc = re.sub(r"<[^>]+>", "", desc)
    desc = desc.replace(" || ", "\n")
    return [l.strip() for l in desc.split("\n") if l.strip()]


def parse_lot(lot: int, desc: str) -> dict:
    """Returns {'bottles': [...], 'unparsed': [...], 'notes': [...]}"""
    bottles, unparsed, notes = [], [], []
    for i, line in enumerate(split_description(desc)):
        sm = _score_re.match(line)
        if sm:
            if bottles:
                bottles[-1].scores.append(f"{sm.group(2)} {sm.group(1)}")
            continue
        if re.match(r"^\s*\[([A-Za-z/]+) (\d+\+?)\]\s*$", line):  # compacted score
            mm = re.match(r"^\s*\[([A-Za-z/]+) (\d+\+?)\]\s*$", line)
            if bottles:
                bottles[-1].scores.append(f"{mm.group(1)} {mm.group(2)}")
            continue
        b = parse_line(line, lot, i)
        if b:
            bottles.append(b)
        elif re.match(r"^(Vintage|NV)\b", line, re.I):
            unparsed.append(line)
        else:
            notes.append(line)  # boilerplate, 'Owc', 'Includes original wooden crate' ...
    return {"bottles": bottles, "unparsed": unparsed, "notes": notes}
