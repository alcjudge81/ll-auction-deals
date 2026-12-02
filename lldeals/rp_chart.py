"""Parse the Robert Parker Wine Advocate vintage chart PDF into JSON, and look wines up in it.

Build (once a year, when RPWA posts a new chart):
    python -m lldeals.rp_chart build <VintageChart.pdf> data/rp_vintage_chart.json

The chart rates a REGION's vintage (e.g. Pomerol 1989 = 96R), not an individual wine.
Letters: T still tannic/youthful, E early maturing, R ready to drink, I irregular,
C caution - may be too old, NT not yet tasted, NV vintage not declared.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict

TOKEN = re.compile(r"^(\d{2,3}[A-Z]?|NT|NV|-|\d{2}-)$")
YEAR = re.compile(r"^(19[6-9]\d|20[0-4]\d)$")


def build(pdf_path: str) -> dict:
    import pdfplumber
    chart: dict[str, dict[str, str]] = defaultdict(dict)
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            # header rows: lines with many 4-digit years
            by_line = defaultdict(list)
            for w in words:
                by_line[round(w["top"] / 3)].append(w)
            year_lines = [ws for ws in by_line.values() if sum(bool(YEAR.match(w["text"])) for w in ws) >= 10]
            if not year_lines:
                continue
            cols = sorted(((w["x0"] + w["x1"]) / 2, w["text"]) for w in year_lines[0] if YEAR.match(w["text"]))
            first_x = cols[0][0] - 25
            header_tops = {round(w["top"]) for ws in year_lines for w in ws}
            # region label lines (left of the first column, not header/country rows)
            label_words = [w for w in words if w["x1"] < first_x and round(w["top"]) not in header_tops
                           and not w["text"].startswith(("Robert", "Parker", "Wine", "Advocate", "Vintage", "Chart"))]
            lines = defaultdict(list)
            for w in label_words:
                lines[round(w["top"] / 3)].append(w)
            label_lines = []
            for k in sorted(lines):
                ws = sorted(lines[k], key=lambda w: w["x0"])
                text = " ".join(w["text"] for w in ws).strip()
                top = sum(w["top"] for w in ws) / len(ws)
                label_lines.append([top, text])
            # merge continuation lines ("... WIEN /" + "BURGENLAND WHITE")
            regions = []
            for top, text in label_lines:
                if regions and regions[-1][1].endswith("/") and top - regions[-1][2] < 30:
                    regions[-1][1] += " " + text
                    regions[-1][2] = top
                else:
                    regions.append([top, text, top])
            # drop pure country headers (a label line with no rating tokens near it is fine to keep;
            # country names alone, e.g. "FRANCE", have no ratings and simply collect nothing)
            cells = defaultdict(list)
            for w in words:
                if not TOKEN.match(w["text"]) or w["x0"] < first_x or round(w["top"]) in header_tops:
                    continue
                cx = (w["x0"] + w["x1"]) / 2
                xcol = min(cols, key=lambda c: abs(c[0] - cx))
                if abs(xcol[0] - cx) > 14:
                    continue
                # nearest region by vertical position (between its first and last label line)
                reg = min(regions, key=lambda r: min(abs(w["top"] - r[0]), abs(w["top"] - r[2])))
                if min(abs(w["top"] - reg[0]), abs(w["top"] - reg[2])) > 22:
                    continue
                cells[(reg[1], xcol[1])].append((w["top"], w["text"]))
            for (region, year), toks in cells.items():
                toks = [t for _, t in sorted(toks)]
                s = "".join(toks).replace("--", "-")
                chart[region][year] = s
    return {k: dict(sorted(v.items(), reverse=True)) for k, v in chart.items() if v}


# --- lookup -----------------------------------------------------------------
# (keyword regex on the normalised catalog wine string, chart region). First match wins.
REGION_RULES = [
    (r"\b(pauillac|st julien|saint julien|st estephe|saint estephe|haut medoc|medoc|moulis|listrac)\b", "BORDEAUX: ST JULIEN/PAUILLAC/ST ESTEPHE"),
    (r"\bmargaux\b(?!.*\b(pavillon blanc)\b)", "BORDEAUX: MARGAUX"),
    (r"\b(graves|pessac|leognan)\b", "BORDEAUX: GRAVES/PESSAC LEOGNAN"),
    (r"\b(pomerol|lalande de pomerol)\b", "BORDEAUX: POMEROL"),
    (r"\b(st emilion|saint emilion|fronsac)\b", "BORDEAUX: ST EMILION"),
    (r"\b(sauternes|barsac)\b", "BORDEAUX: BARSAC/SAUTERNES"),
    (r"\b(beaujolais|morgon|fleurie|moulin a vent|brouilly|julienas|chenas|chiroubles|regnie|saint amour)\b", "BURGUNDY: BEAUJOLAIS"),
    (r"\b(meursault|montrachet|chablis|corton charlemagne|pouilly fuisse|macon|blanc|saint veran|charlemagne)\b", "BURGUNDY (WHITE)"),
    (r"\b(chambertin|musigny|vougeot|echezeaux|romanee|richebourg|la tache|nuits|vosne|morey|gevrey|chambolle|clos de la roche|clos st denis|clos saint denis|clos de tart|bonnes mares|marsannay|fixin|lambrays)\b", "BURGUNDY: COTE DE NUITS (RED)"),
    (r"\b(pommard|volnay|beaune|aloxe|corton|savigny|santenay|chassagne|monthelie|auxey|blagny|hospices)\b", "BURGUNDY: COTE DE BEAUNE (RED)"),
    (r"\bchampagne\b|\b(dom perignon|krug|cristal|salon|bollinger|taittinger|veuve clicquot|moet|pol roger|billecart|laurent perrier|piper heidsieck)\b", "CHAMPAGNE"),
    (r"\b(chateauneuf|gigondas|vacqueyras|cotes du rhone)\b", "RHONE: CHATEAUNEUF DU PAPE"),
    (r"\b(cote rotie|hermitage|cornas|saint joseph|st joseph|crozes)\b", "RHONE: COTE ROTIE/HERMITAGE"),
    (r"\b(alsace|gewurztraminer)\b", "ALSACE"),
    (r"\b(sancerre|pouilly fume|vouvray|savennieres|muscadet)\b", "LOIRE VALLEY (WHITE)"),
    (r"\b(chinon|bourgueil|saumur champigny)\b", "LOIRE VALLEY (RED)"),
    (r"\bbarbaresco\b", "PIEDMONT: BARBARESCO"),
    (r"\b(barolo|langhe|nebbiolo|gaja)\b", "PIEDMONT: BAROLO"),
    (r"\b(etna)\b", "SICILY: ETNA ROSSO"),
    (r"\b(taurasi)\b", "CAMPANIA: TAURASI"),
    (r"\b(port|porto|taylor|fonseca|graham|dow s|warre|quinta do noval|croft|sandeman|cockburn)\b", "PORTUGAL (VINTAGE PORT)"),
    (r"\b(rioja)\b", "RIOJA"),
    (r"\b(ribera del duero|vega sicilia|pingus|toro|numanthia)\b", "CASTILLA LEÓN: RIBERA DEL DUERO"),
    (r"\b(priorat)\b", "CATALONIA: PRIORAT"),
    (r"\b(mosel|nahe|riesling)\b", "MOSEL AND NAHE WHITE"),
    (r"\b(paso robles)\b", "CENTRAL COAST: PASO ROBLES"),
    (r"\b(santa barbara|santa rita|sta rita|santa maria|santa ynez|ballard canyon)\b", "CENTRAL COAST: SANTA BARBARA"),
    (r"\b(pinot noir)\b.*\b(napa|sonoma|russian river|anderson valley|carneros|california)\b|\b(russian river|anderson valley|sonoma coast)\b", "NORTH COAST PINOT NOIR"),
    (r"\b(chardonnay)\b", "NORTH COAST CHARDONNAY"),
    (r"\b(zinfandel)\b", "NORTH COAST ZINFANDEL"),
    (r"\b(napa|sonoma|oakville|rutherford|stags leap|howell mountain|spring mountain|st helena|calistoga|alexander valley|mount veeder|diamond mountain|opus one|dominus|harlan|bond|screaming eagle|caymus|quintessa)\b", "NORTH COAST CABERNET SAUVIGNON"),
    (r"\b(brunello|montalcino)\b", "TUSCANY: BRUNELLO DI MONTALCINO"),
    (r"\b(bolgheri|sassicaia|ornellaia|masseto|guado al tasso|grattamacco)\b", "TUSCANY: BOLGHERI SUPERIORE"),
    (r"\b(chianti|toscana|tuscany|solaia|tignanello|flaccianello|cepparello|percarlo|apparita|campaccio)\b", "TUSCANY: CHIANTI CLASSICO"),
    (r"\b(amarone|valpolicella|recioto|quintarelli|dal forno)\b", "VENETO: AMARONE DELLA VALPOLICELLA"),
    (r"\b(willamette|dundee|eola|chehalem|ribbon ridge|yamhill|oregon)\b", "WILLAMETTE VALLEY PINOT NOIR AND"),
    (r"\b(barossa|mclaren|penfolds|grange|torbreck|clarendon)\b", "SOUTH AUSTRALIA: BAROSSA / MCLAREN VALE"),
    (r"\b(maipo|colchagua|aconcagua|almaviva|don melchor|chile)\b", "CHILE"),
    (r"\b(mendoza|cheval des andes|catena|argentina)\b", "ARGENTINA"),
]


def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def find_region(wine: str, chart: dict) -> str | None:
    w = _norm(wine)
    for pat, region in REGION_RULES:
        if re.search(pat, w):
            if region in chart:
                return region
            # chart names vary slightly between editions; fall back to a prefix match
            pref = region.split(":")[0].split("(")[0].strip()
            cands = [r for r in chart if r.startswith(pref)]
            if cands:
                return cands[0]
    return None


def lookup(wine: str, vintage: str, chart: dict) -> dict:
    region = find_region(wine, chart)
    if not region or not vintage.isdigit():
        return {"region": region, "rating": None}
    return {"region": region, "rating": chart.get(region, {}).get(vintage)}


if __name__ == "__main__":
    if sys.argv[1] == "build":
        data = build(sys.argv[2])
        json.dump(data, open(sys.argv[3], "w"), indent=1, ensure_ascii=False)
        print(f"{len(data)} regions -> {sys.argv[3]}")
