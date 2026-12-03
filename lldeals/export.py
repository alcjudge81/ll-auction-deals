"""Flatten scored lots into the two row files the deals dashboard reads."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

AUCTION_NAMES = {}


def export(auctions: dict[str, str], data_dir: Path, out_dir: Path, factor: float, target: float,
           max_per_btl: float | None = 80):
    """auctions: {auction_id: display name}."""
    lots_rows, line_rows = [], []
    skipped = {}
    for aid, name in auctions.items():
        scored = json.loads((data_dir / f"{aid}_scored.json").read_text())
        for r in scored:
            if max_per_btl and (r["all_in_per_btl"] is None or r["all_in_per_btl"] > max_per_btl):
                skipped[name] = skipped.get(name, 0) + 1
                continue
            t = r.get("triage") or {}
            # verified = at least one bottle priced at a real retailer (estimates alone don't count)
            verified = r["retail_total"] is not None and r["coverage"] > 0
            lid = f"{aid}-{r['lot']}"
            first = r["lines"][0] if r["lines"] else {}
            lots_rows.append(dict(
                lot_id=lid, auction=name, lot=r["lot"], url=r["url"],
                wine=r["summary"],
                mixed="yes" if r["is_mixed"] else "no", bottles=r["btl_equiv"],
                ask=r["ask"], bids=r["bids"] or 0, all_in=r["all_in"], all_in_per_btl=r["all_in_per_btl"],
                retail_total=r["retail_total"], retail_per_btl=r["retail_per_btl"],
                discount=round(r["discount"] * 100, 1) if r["discount"] is not None else None,
                coverage=round(r["coverage"] * 100), estimated=round((r.get("estimated_share") or 0) * 100),
                max_bid=r["max_bid_for_target"],
                tier=r["tier"] if verified else "Not verified",
                confidence=r["confidence"] if verified else "",
                proxy="yes" if r["any_proxy"] else "no",
                condition_risk=r["risk_label"] or "none",
                condition_notes="; ".join(r["risk_notes"][:4]),
                est_low=t.get("est_low"), est_high=t.get("est_high"),
                est_discount=round(t["est_discount"] * 100, 1) if t.get("est_discount") is not None else None,
                verified="yes" if verified else "no",
                rp_vintage=(first.get("rp_vintage") or "") if not r["is_mixed"] else
                           ", ".join(f"{ln['vintage']} {ln['rp_vintage']}" for ln in r["lines"] if ln.get("rp_vintage"))[:60],
            ))
            for i, ln in enumerate(r["lines"]):
                line_rows.append(dict(
                    line_id=f"{lid}-{i}", lot_id=lid, auction=name, lot=r["lot"], vintage=ln["vintage"],
                    wine=ln["wine"], qty=ln["qty"], size_ml=ln["size_ml"], condition=ln["condition"] or "",
                    risk=ln["risk"], unit_retail=ln["unit_retail"], line_retail=ln["line_retail"],
                    retail_per_750=round(ln["unit_retail"] * 750 / ln["size_ml"], 2) if ln["unit_retail"] and ln["size_ml"] else None,
                    retailer=ln["retailer"] or "", retail_url=ln["retail_url"] or "",
                    basis=ln.get("basis") or "", retail_vintage=ln["retail_vintage"] or "",
                    confidence=ln["confidence"] or "", identified_as=ln["identified_as"] or "",
                    price_notes=ln["price_notes"] or "",
                    exact_vintage_price=ln.get("exact_vintage_price") or "",
                    rp_vintage=ln.get("rp_vintage") or "", rp_region=ln.get("rp_region") or "",
                ))
    meta = dict(generated_at=datetime.now(timezone.utc).isoformat(), factor=factor, target_discount=target)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "lots.json").write_text(json.dumps({"rows": lots_rows, "meta": [
        {"label": "All-in factor", "value": f"{factor} x asking bid (20% buyer's premium + ~7.5% Orange County NC tax + buffer)"},
        {"label": "Max bid target", "value": f"highest hammer that still leaves {int(target*100)}% below retail, all-in"},
        {"label": "Per-bottle cap", "value": (f"${max_per_btl:g} per 750ml all-in at the current asking bid" if max_per_btl else "none")},
        {"label": "Lots over the cap (not shown)", "value": "; ".join(f"{k}: {v}" for k, v in skipped.items()) or "0"},
        {"label": "Generated", "value": meta["generated_at"]},
    ]}, indent=0))
    (out_dir / "lines.json").write_text(json.dumps({"rows": line_rows, "meta": [
        {"label": "Retail benchmark", "value": "lowest in-stock price at a trustworthy US retailer for the same wine and size in its current release; exact-vintage listings shown as context. Without a current release: exact-vintage listing, then neighbouring vintage, sold-out listing or winery release (flagged)"},
        {"label": "Generated", "value": meta["generated_at"]},
    ]}, indent=0))
    return len(lots_rows), len(line_rows), skipped
