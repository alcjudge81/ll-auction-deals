"""Combine parsed lots with retail benchmarks and score each lot as a deal."""
from __future__ import annotations

import math
import re

CONF_RANK = {"high": 3, "medium": 2, "low": 1, "none": 0, None: 0}
RISK_LABEL = {0: "", 1: "minor", 2: "moderate", 3: "high", 4: "severe"}


def bid_increment(amount: float) -> int:
    """Leland Little increments (observed: <$500: $25, $500-999: $50, $1000-2499: $100)."""
    if amount < 500:
        return 25
    if amount < 1000:
        return 50
    if amount < 2500:
        return 100
    if amount < 5000:
        return 250
    return 500


def floor_to_increment(x: float) -> int:
    if x <= 0:
        return 0
    inc = bid_increment(x)
    return int(math.floor(x / inc) * inc)


def _num(v):
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


def _exact_context(pr: dict | None) -> str:
    """Short text of what the exact auction vintage sells for (context, not the benchmark)."""
    if not pr:
        return ""
    b, so = pr.get("best") or {}, pr.get("sold_out_exact") or {}
    if pr.get("exact_vintage") and _num(b.get("price")):
        return f"${b['price']:,.2f} at {b.get('retailer')}" + ("" if b.get("in_stock") else " (stock unclear)")
    if _num(so.get("price")):
        return f"${so['price']:,.2f} at {so.get('retailer')} (sold out)"
    return ""


def unit_benchmark(price_rec: dict | None) -> tuple[float | None, dict]:
    """Per-bottle (catalog size) retail benchmark.

    1. An active exact-vintage listing: the lower of its single and discount price.
    2. Otherwise the LOWEST of the available fallbacks (conservative): an active proxy
       vintage, a sold-out exact-vintage listing, or the winery release price.
    Returns (price, info) where info has retailer/url/... plus 'basis'.
    """
    if not price_rec:
        return None, {}
    # Primary benchmark: the current release (reliable, widely listed). Exact-vintage
    # listings are context only, used when no current release could be found.
    cr = price_rec.get("current_release") or None
    if cr and cr.get("in_stock") is not False:
        p = min([v for v in (_num(cr.get("price")), _num(cr.get("discount_price"))) if v] or [None], key=lambda x: x or 9e9)
        if p:
            tag = "current release " + str(cr.get("vintage") or "")
            if price_rec.get("size_proxy"):
                tag += " (size scaled)"
            return p, {**cr, "basis": tag.strip()}
    best = price_rec.get("best") or None
    if best is not None and best.get("in_stock") is False:
        # A 'best' the agent couldn't confirm in stock is only a listing price: demote it.
        so = price_rec.get("sold_out_exact")
        if price_rec.get("exact_vintage") and not (so and _num(so.get("price"))):
            price_rec = {**price_rec, "sold_out_exact": {**best, "note": "listing, stock not confirmed"}}
        best = None
    exact = bool(price_rec.get("exact_vintage")) and best is not None
    if best:
        p = min([v for v in (_num(best.get("price")), _num(best.get("discount_price"))) if v] or [None], key=lambda x: x or 9e9)
    else:
        p = None
    if exact and p:
        return p, {**best, "basis": "active exact" + (" (size scaled)" if price_rec.get("size_proxy") else "")}
    options = []
    if best and p:
        options.append((p, {**best, "basis": f"active proxy vintage {best.get('vintage')}"}))
    so = price_rec.get("sold_out_exact") or None
    if so and _num(so.get("price")):
        options.append((_num(so["price"]), {**so, "in_stock": False, "vintage": None, "basis": "sold-out exact-vintage listing"}))
    wr = price_rec.get("winery_release") or None
    if wr and _num(wr.get("price")):
        options.append((_num(wr["price"]), {**wr, "retailer": "Winery release", "basis": "winery release price"}))
    if not options:
        return None, {}
    price, info = min(options, key=lambda o: o[0])
    if len(options) > 1:
        info = {**info, "basis": info["basis"] + " (lowest of %d fallbacks)" % len(options)}
    return price, info


def score_lots(lots: list[dict], prices: dict[str, dict], factor: float = 1.30,
               target_discount: float = 0.30, max_per_btl: float | None = 80,
               rp_chart: dict | None = None, triage: dict | None = None) -> list[dict]:
    from .rp_chart import lookup as rp_lookup
    triage = triage or {}
    out = []
    for L in lots:
        ask = L.get("ask") or 0
        all_in = ask * factor
        retail_total, priced_beq, est_beq, lines = 0.0, 0.0, 0.0, []
        worst_conf, any_proxy, risk, risk_notes = 3, False, 0, []
        for b in L["bottles"]:
            pr = prices.get(b["key"])
            unit, best = unit_benchmark(pr)
            conf = pr.get("confidence") if pr else None
            estimated = False
            if not unit:
                # No retailer price found. Never value the bottle at zero: fall back to the
                # knowledge-based current-release estimate (low end, so the deal isn't overstated).
                t = triage.get(b["key"])
                if t and t.get("low"):
                    unit, estimated, conf = float(t["low"]), True, "estimate"
                    best = {"basis": f"rough estimate, no retailer found (${t['low']:.0f}-{t['high']:.0f}, "
                                     f"{t.get('basis', '')})".replace(", )", ")"),
                            "retailer": None, "url": None, "vintage": None, "flags": ["triage_estimate"]}
            # "fallback" = neither a current-release price nor an in-stock exact-vintage listing
            proxy = bool(best) and not (best.get("basis", "").startswith("current release")
                                        or best.get("basis", "").startswith("active exact"))
            line_retail = unit * b["qty"] if unit else None
            if line_retail:
                retail_total += line_retail
                if estimated:
                    est_beq += b["btl_equiv"]   # shown separately as "% estimated"; confidence is for verified lines
                else:
                    priced_beq += b["btl_equiv"]
                    worst_conf = min(worst_conf, CONF_RANK[conf])
                any_proxy |= proxy
            else:
                worst_conf = 0
            rp = rp_lookup(b["wine"], b["vintage"], rp_chart) if rp_chart else {"region": None, "rating": None}
            if rp["rating"] and rp["rating"].endswith("C"):
                # RP vintage chart "C" = caution, may be too old: treat like a serious condition flag
                b = {**b, "risk": max(b["risk"], 3),
                     "risk_notes": b["risk_notes"] + [f"RP vintage chart {rp['rating']} (caution, may be too old)"]}
            risk = max(risk, b["risk"])
            risk_notes += [f"{b['vintage']} {b['wine'][:28]}: {n}" for n in b["risk_notes"]] if L["is_mixed"] else b["risk_notes"]
            lines.append(dict(
                vintage=b["vintage"], wine=b["wine"], qty=b["qty"], size_ml=b["size_ml"],
                condition=b["condition_raw"], risk=b["risk"], scores=b.get("scores", []),
                identified_as=(pr or {}).get("identified_as", ""),
                unit_retail=unit, line_retail=line_retail,
                retailer=best.get("retailer") if best else None, retail_url=best.get("url") if best else None,
                basis=best.get("basis") if best else None,
                exact_vintage_price=_exact_context(pr),
                rp_vintage=rp["rating"] or "", rp_region=rp["region"] or "",
                retail_vintage=best.get("vintage") if best else None,
                evidence=best.get("evidence") if best else None,
                flags=(best.get("flags") if best else []) or [],
                exact_vintage=(pr or {}).get("exact_vintage"), size_proxy=(pr or {}).get("size_proxy"),
                confidence=conf, estimated=estimated, price_notes=(pr or {}).get("notes", ""),
                others=(pr or {}).get("others", []),
            ))
        beq = L["btl_equiv"] or 0
        coverage = priced_beq / beq if beq else 0            # share verified against a retailer
        valued = (priced_beq + est_beq) / beq if beq else 0   # share with any value (verified or estimated)
        discount = (1 - all_in / retail_total) if retail_total else None
        if discount is not None and valued < 0.999:
            # some bottles have no value at all yet: the % is only a floor, and a negative floor
            # says nothing (it would read as "above retail" for a lot that may be a bargain)
            discount = discount if discount > 0 else None
        # Highest hammer bid that keeps BOTH the target discount and the per-bottle cap (all-in).
        limits = []
        if retail_total:
            limits.append(retail_total * (1 - target_discount) / factor)
        if max_per_btl and L["btl_equiv"]:
            limits.append(max_per_btl * L["btl_equiv"] / factor)
        max_bid = floor_to_increment(min(limits)) if (retail_total and limits and valued >= 0.999) else None
        over_cap = bool(max_per_btl and L["btl_equiv"] and all_in / L["btl_equiv"] > max_per_btl)
        conf_label = {3: "high", 2: "medium", 1: "low", 0: "none"}[worst_conf]
        if not priced_beq:
            tier = "Unpriced"          # nothing found at a retailer (any value shown is a rough estimate)
        elif discount is None:
            tier = "Partial"
        elif coverage < 0.999:
            tier = "Partial"
        elif discount >= 0.25 and risk >= 3:
            tier = "Risky condition"   # cheap, but fill/ullage/seepage makes it a gamble
        elif discount >= 0.40 and worst_conf >= 2 and risk <= 1:
            tier = "Strong"
        elif discount >= 0.25 and worst_conf >= 1 and risk <= 2:
            tier = "Good"
        elif discount >= 0.10:
            tier = "Marginal"
        else:
            tier = "No edge"
        out.append(dict(
            lot=L["lot"], id=L["id"], url=L["url"], ask=ask, high=L.get("high"), bids=L.get("bids"),
            n_lines=len(L["bottles"]), is_mixed=L["is_mixed"], btl_equiv=beq,
            all_in=round(all_in, 2), all_in_per_btl=round(all_in / beq, 2) if beq else None,
            retail_total=round(retail_total, 2) if retail_total else None,
            retail_per_btl=round(retail_total / beq, 2) if (retail_total and beq) else None,
            coverage=round(coverage, 3), valued=round(valued, 3), estimated_share=round(est_beq / beq, 3) if beq else 0,
            discount=round(discount, 4) if discount is not None else None,
            max_bid_for_target=max_bid, target_discount=target_discount,
            confidence=conf_label, any_proxy=any_proxy, risk=risk, risk_label=RISK_LABEL[risk],
            risk_notes=risk_notes, tier=tier, lines=lines, over_cap=over_cap, max_per_btl=max_per_btl,
            summary=lot_name(L),
        ))
    tier_order = {"Strong": 0, "Good": 1, "Marginal": 2, "Risky condition": 3, "Partial": 4, "No edge": 5, "Unpriced": 6}
    out.sort(key=lambda r: (tier_order[r["tier"]], -(r["discount"] or -9)))
    return out


# ---------------------------------------------------------------------------------------------
# Short display name for a lot (from the Lot Details lines; the catalog title only for 3+ wines)
_GENERIC = re.compile(r"^(premier cru|1er cru|grand cru|red|white|red wine|white wine|blanc|rouge|"
                      r"proprietary red|proprietary blend)$", re.I)


def _norm_id(w: str) -> str:
    import unicodedata
    w = unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()
    w = re.sub(r"\b(domaine|dom\.|chateau|premier cru|1er cru|grand cru)\b", " ", w)
    return re.sub(r"[^a-z0-9]+", " ", w).strip()


_REGIONISH = re.compile(r"(valley|county|coast|district|hills|mountain|highlands|napa|sonoma|paso robles|"
                        r"willamette|santa barbara|walla walla|columbia valley)$", re.I)


_GRAPE = re.compile(r"(cabernet|syrah|sirah|shiraz|pinot|zinfandel|grenache|merlot|chardonnay|sauvignon|riesling|"
                    r"malbec|sangiovese|nebbiolo|tempranillo|franc|blend|viognier|semillon|mourvedre|"
                    r"^(brut|extra brut|brut nature|rose|blanc de blancs|blanc de noirs|reserve|riserva|cuvee|sec|demi-sec)$)", re.I)


def _parts(w: str) -> list[str]:
    ps = [p.strip() for p in w.split(",") if p.strip() and not _GENERIC.match(p.strip())]
    # drop a trailing US region ("..., Cabernet Sauvignon, Napa Valley") when enough is left to name the wine
    while len(ps) > 2 and _REGIONISH.search(ps[-1]):
        ps.pop()
    return ps


def _vintages(vs: list[str]) -> str:
    nums = sorted({v for v in vs if v.isdigit()}, key=int)
    nv = "NV" if any(not v.isdigit() for v in vs) else ""
    if not nums:
        return nv
    if len(nums) == 1:
        out = nums[0]
    elif [int(v) for v in nums] == list(range(int(nums[0]), int(nums[-1]) + 1)):
        out = f"{nums[0]}-{nums[-1][2:] if nums[0][:2] == nums[-1][:2] else nums[-1]}"
    elif len(nums) <= 3:
        out = "/".join(nums)
    else:
        out = f"{nums[0]}-{nums[-1]}"
    return f"{out} + NV" if nv else out


def _size(sizes: set) -> str:
    sizes = {s for s in sizes if s and s != 750}
    if not sizes:
        return ""
    lab = {375: "half bottles", 1500: "magnums", 3000: "3L"}
    return " (" + ", ".join(lab.get(s, f"{s / 1000:g}L" if s >= 1000 else f"{s}ml") for s in sorted(sizes)) + ")"


def lot_name(L: dict) -> str:
    bs = L.get("bottles") or []
    if not bs:
        return (L.get("title") or "(no parsed bottles)").strip()
    groups: dict[str, list[dict]] = {}
    for b in bs:
        groups.setdefault(_norm_id(b["wine"]), []).append(b)
    if len(groups) == 1:
        g = next(iter(groups.values()))
        return f"{_vintages([b['vintage'] for b in g])} {', '.join(_parts(g[0]['wine']))}{_size({b['size_ml'] for b in g})}".strip()
    if len(groups) == 2:
        gs = list(groups.values())
        ps = [_parts(g[0]["wine"]) for g in gs]
        shared, at = None, None
        if len(ps[0]) > 1 and len(ps[1]) > 1:
            if _norm_id(ps[0][-1]) == _norm_id(ps[1][-1]) and not _REGIONISH.search(ps[0][-1]) \
                    and not _GRAPE.search(ps[0][-1]):
                shared, at = ps[0][-1], -1                          # Old World style: producer last
            elif _norm_id(ps[0][0]) == _norm_id(ps[1][0]):        # New World style: producer first
                shared, at = ps[0][0], 0
        bits = []
        for g, p in zip(gs, ps):
            name = ", ".join(p[1:] if at == 0 else p[:-1] if at == -1 else p)
            bits.append(f"{_vintages([b['vintage'] for b in g])} {name}{_size({b['size_ml'] for b in g})}".strip())
        return (f"{shared}: " if shared else "") + " + ".join(bits)
    t = re.sub(r"\s*\(\s*\d+\s*(BT|BTS|BTL|BOTTLES?)\s*\)\s*$", "", (L.get("title") or "").strip(), flags=re.I)
    t = re.sub(r"\s*Mixed Lot\s*$", "", t, flags=re.I).strip()
    return t or f"{len(groups)} wines"
