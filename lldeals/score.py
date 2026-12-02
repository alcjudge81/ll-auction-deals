"""Combine parsed lots with retail benchmarks and score each lot as a deal."""
from __future__ import annotations

import math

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
               rp_chart: dict | None = None) -> list[dict]:
    from .rp_chart import lookup as rp_lookup
    out = []
    for L in lots:
        ask = L.get("ask") or 0
        all_in = ask * factor
        retail_total, priced_beq, lines = 0.0, 0.0, []
        worst_conf, any_proxy, risk, risk_notes = 3, False, 0, []
        for b in L["bottles"]:
            pr = prices.get(b["key"])
            unit, best = unit_benchmark(pr)
            conf = pr.get("confidence") if pr else None
            # "fallback" = neither a current-release price nor an in-stock exact-vintage listing
            proxy = bool(best) and not (best.get("basis", "").startswith("current release")
                                        or best.get("basis", "").startswith("active exact"))
            line_retail = unit * b["qty"] if unit else None
            if line_retail:
                retail_total += line_retail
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
                confidence=conf, price_notes=(pr or {}).get("notes", ""),
                others=(pr or {}).get("others", []),
            ))
        beq = L["btl_equiv"] or 0
        coverage = priced_beq / beq if beq else 0
        discount = (1 - all_in / retail_total) if retail_total else None
        # Highest hammer bid that keeps BOTH the target discount and the per-bottle cap (all-in).
        limits = []
        if retail_total:
            limits.append(retail_total * (1 - target_discount) / factor)
        if max_per_btl and L["btl_equiv"]:
            limits.append(max_per_btl * L["btl_equiv"] / factor)
        max_bid = floor_to_increment(min(limits)) if (retail_total and limits) else None
        over_cap = bool(max_per_btl and L["btl_equiv"] and all_in / L["btl_equiv"] > max_per_btl)
        conf_label = {3: "high", 2: "medium", 1: "low", 0: "none"}[worst_conf]
        if discount is None:
            tier = "Unpriced"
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
            coverage=round(coverage, 3), discount=round(discount, 4) if discount is not None else None,
            max_bid_for_target=max_bid, target_discount=target_discount,
            confidence=conf_label, any_proxy=any_proxy, risk=risk, risk_label=RISK_LABEL[risk],
            risk_notes=risk_notes, tier=tier, lines=lines, over_cap=over_cap, max_per_btl=max_per_btl,
            summary=(f"{L['bottles'][0]['vintage']} {L['bottles'][0]['wine']}" if not L["is_mixed"]
                     else f"Mixed lot: {len(L['bottles'])} wines") if L["bottles"] else "(no parsed bottles)",
        ))
    tier_order = {"Strong": 0, "Good": 1, "Marginal": 2, "Risky condition": 3, "Partial": 4, "No edge": 5, "Unpriced": 6}
    out.sort(key=lambda r: (tier_order[r["tier"]], -(r["discount"] or -9)))
    return out
