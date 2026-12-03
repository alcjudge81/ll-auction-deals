"""Leland Little auction deal finder: command-line steps.

  python run.py ingest  <harvest.json|.tsv> <auction_id>         parse lots -> data/<id>_lots.json
  python run.py queue   <auction_id> [--max-age-days 14] [--batch 10] [--max-per-btl N]
                                                                  unique wines not in the price cache -> data/batches/
  python run.py merge                                             data/prices/*.json -> data/price_cache.json
  python run.py score   <auction_id> [--factor 1.30] [--target 0.30]  -> data/<id>_scored.json + .csv

Pricing itself is done by LLM agents that follow prompts/pricing_agent.md, one per batch file.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from lldeals.ingest import load_lots, pricing_queue
from lldeals.score import score_lots

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CACHE = DATA / "price_cache.json"
TRIAGE_CACHE = DATA / "triage_cache.json"
DEFAULT_MAX_PER_BTL = 80.0   # user default: skip lots costing more than this per 750ml, all-in


def load_cache() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def cmd_ingest(a):
    lots = load_lots(a.src)
    out = DATA / f"{a.auction}_lots.json"
    out.write_text(json.dumps(lots, indent=1))
    unparsed = [u for l in lots for u in l["unparsed"]]
    print(f"{len(lots)} lots, {sum(l['is_mixed'] for l in lots)} mixed, "
          f"{len(pricing_queue(lots))} unique wines, {len(unparsed)} unparsed lines -> {out}")
    for u in unparsed[:20]:
        print("  UNPARSED:", u)


def cmd_queue(a):
    lots = json.loads((DATA / f"{a.auction}_lots.json").read_text())
    if a.max_per_btl:
        lots = [l for l in lots if l["btl_equiv"] and (l["ask"] or 0) * a.factor / l["btl_equiv"] <= a.max_per_btl]
    cache = load_cache()
    cutoff = datetime.now(timezone.utc) - timedelta(days=a.max_age_days)
    todo = [e for e in pricing_queue(lots)
            if not (e["key"] in cache and datetime.fromisoformat(cache[e["key"]]["checked_at"]) >= cutoff)]
    bdir = DATA / "batches"
    bdir.mkdir(exist_ok=True)
    for f in bdir.glob("*.json"):
        f.unlink()
    for i in range(0, len(todo), a.batch):
        part = [{k: e[k] for k in ("key", "vintage", "wine", "size_ml")} for e in todo[i:i + a.batch]]
        (bdir / f"b{i // a.batch:02d}.json").write_text(json.dumps(part, indent=1))
    print(f"{len(todo)} wines need pricing -> {len(list(bdir.glob('*.json')))} batches in {bdir}")


def cmd_harvest(a):
    import re
    from lldeals.harvest import harvest
    for url in a.urls:
        aid = re.findall(r"/(\d+)(?:/|$)", url)[-1]
        data = harvest(url)
        (DATA / f"{aid}_harvest.json").write_text(json.dumps(data, indent=1))
        a2 = argparse.Namespace(src=str(DATA / f"{aid}_harvest.json"), auction=aid)
        name = data["lots"][0].get("auction") if data["lots"] else aid
        print(f"[{aid}] {name}: {len(data['lots'])} lots")
        cmd_ingest(a2)


def cmd_triage_queue(a):
    tri = load_triage()
    todo = {}
    skipped = 0
    for aid in a.auctions:
        lots = json.loads((DATA / f"{aid}_lots.json").read_text())
        if a.max_per_btl:
            # asking bids only go up, so a lot already over the per-750ml cap can never come back under it
            keep = [L for L in lots if not (L.get("btl_equiv") and L.get("ask")
                                            and L["ask"] * a.factor / L["btl_equiv"] > a.max_per_btl)]
            skipped += len(lots) - len(keep)
            lots = keep
        for e in pricing_queue(lots):
            if e["key"] not in tri or not tri[e["key"]].get("cr"):   # re-estimate pre-current-release entries
                todo.setdefault(e["key"], e)
    tdir = DATA / "triage_in"
    tdir.mkdir(exist_ok=True)
    for f in tdir.glob("*.json"):
        f.unlink()
    L = list(todo.values())
    for i in range(0, len(L), a.batch):
        (tdir / f"t{i // a.batch:02d}.json").write_text(json.dumps(
            [{k: e[k] for k in ("key", "vintage", "wine", "size_ml")} for e in L[i:i + a.batch]], indent=0))
    print(f"{len(L)} wines need a triage estimate -> {len(list(tdir.glob('*.json')))} batches in {tdir}"
          + (f" ({skipped} lots skipped: already over ${a.max_per_btl:g} per 750ml all-in)" if skipped else ""))


def cmd_add_price(a):
    """Record a wine.com / Total Wine (or any) observation the orchestrator found itself."""
    cache = load_cache()
    if a.key not in cache:
        raise SystemExit(f"unknown key {a.key}; price it with an agent first")
    r = cache[a.key]
    obs = {"retailer": a.retailer, "price": a.price, "vintage": a.vintage or a.key.split("|")[0],
           "size_ml": int(a.key.split("|")[2]), "in_stock": {"yes": True, "no": False}.get(a.stock),
           "url": a.url, "evidence": "search_extract", "flags": ["orchestrator_cross_check"]}
    r.setdefault("others", []).append(obs)
    exact = obs["vintage"] == a.key.split("|")[0]
    if exact and obs["in_stock"] is not False:
        b = r.get("best") or {}
        if not b or not r.get("exact_vintage") or (b.get("price") or 9e9) > a.price:
            if obs["in_stock"] is None:
                obs["flags"].append("stock_unconfirmed")
            r["best"], r["exact_vintage"] = obs, True
            if r.get("confidence") in (None, "none", "low"):
                r["confidence"] = "medium"
    elif exact and obs["in_stock"] is False:
        so = r.get("sold_out_exact") or {}
        if not so or (so.get("price") or 9e9) > a.price:
            r["sold_out_exact"] = {"retailer": a.retailer, "price": a.price, "url": a.url, "note": "sold out (search extract)"}
    CACHE.write_text(json.dumps(cache, indent=1))
    print("updated", a.key, "->", (r.get("best") or {}).get("retailer"), (r.get("best") or {}).get("price"))


def cmd_export_new(a):
    """Write the price records checked in the last N hours to one compact file (for Drive hand-off)."""
    cache = load_cache()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=a.hours)
    new = []
    for k, r in cache.items():
        if datetime.fromisoformat(r["checked_at"]) >= cutoff:
            r = dict(r)
            r["others"] = (r.get("others") or [])[:3]   # keep the file small
            new.append(r)
    out = Path(a.out)
    out.write_text(json.dumps(new, separators=(",", ":")))
    print(f"{len(new)} price records checked in the last {a.hours}h -> {out} ({out.stat().st_size} bytes)")


def cmd_merge(a):
    cache = load_cache()
    now = datetime.now(timezone.utc).isoformat()
    n = 0
    for f in sorted(glob.glob(str(DATA / "prices" / "*.json"))):
        try:
            recs = json.loads(Path(f).read_text())
        except json.JSONDecodeError as e:
            print("BAD JSON", f, e)
            continue
        for r in recs:
            r.setdefault("checked_at", now)
            old = cache.get(r["key"])
            if old and old.get("checked_at", "") > r["checked_at"]:
                continue  # never replace a newer price with an older one
            cache[r["key"]] = r
            n += 1
        done = DATA / "prices" / "merged"
        done.mkdir(exist_ok=True)
        Path(f).rename(done / Path(f).name)
    CACHE.write_text(json.dumps(cache, indent=1))
    print(f"merged {n} price records; cache now {len(cache)} wines")
    tri = load_triage()
    TRIAGE_CACHE.write_text(json.dumps(tri, indent=0))
    print(f"triage cache now {len(tri)} wines")


def load_triage() -> dict:
    t = json.loads(TRIAGE_CACHE.read_text()) if TRIAGE_CACHE.exists() else {}
    for f in sorted(glob.glob(str(DATA / "triage_out" / "*.json"))):
        for r in json.loads(Path(f).read_text()):
            t[r["key"]] = r
    return t


def triage_lot(L: dict, tri: dict, factor: float) -> dict:
    """Rough (unverified) lot value from the knowledge-only estimates."""
    lo = hi = 0.0
    fam = 3
    missing = 0
    for b in L["bottles"]:
        r = tri.get(b["key"])
        if not r:
            missing += 1
            continue
        lo += b["qty"] * float(r["low"])
        hi += b["qty"] * float(r["high"])
        fam = min(fam, int(r.get("familiarity", 0)))
    all_in = (L.get("ask") or 0) * factor
    mid = (lo + hi) / 2
    return dict(est_low=round(lo), est_high=round(hi), est_mid=round(mid), familiarity=fam if not missing else 0,
                est_discount=round(1 - all_in / mid, 3) if mid else None,
                est_discount_best=round(1 - all_in / hi, 3) if hi else None,
                est_savings=round(mid - all_in) if mid else None)


def cmd_candidates(a):
    """Pick the wines worth careful pricing: those in lots that could be deals at current bids."""
    tri = load_triage()
    cache = load_cache()
    cutoff = datetime.now(timezone.utc) - timedelta(days=a.max_age_days)
    retry_cutoff = datetime.now(timezone.utc) - timedelta(days=2)

    def fresh(k):
        # priced wines are reused for --max-age-days; wines nobody could price are retried after 2 days
        if k not in cache or "current_release" not in cache[k]:
            return False   # never priced, or priced before current release became the benchmark
        t = datetime.fromisoformat(cache[k]["checked_at"])
        return t >= (cutoff if cache[k].get("confidence") not in (None, "none") else retry_cutoff)
    cands = []
    for aid in a.auctions:
        for L in json.loads((DATA / f"{aid}_lots.json").read_text()):
            if not L["bottles"] or not L.get("ask"):
                continue
            t = triage_lot(L, tri, a.factor)
            if t["est_discount_best"] is None or t["est_discount_best"] < a.threshold:
                continue
            if a.max_per_btl and L["btl_equiv"] and L["ask"] * a.factor / L["btl_equiv"] > a.max_per_btl:
                continue
            if max(b["risk"] for b in L["bottles"]) >= 4 and not a.keep_risky:
                continue
            cands.append((t["est_discount"] or 0, t["est_savings"] or 0, aid, L))
    # most promising first: big estimated discount, then big dollar savings
    cands.sort(key=lambda c: (-(c[0] >= 0.35), -c[1]))
    wines, order = {}, []
    for disc, sav, aid, L in cands:
        keys = [b["key"] for b in L["bottles"] if not fresh(b["key"])]
        new = [k for k in dict.fromkeys(keys) if k not in wines]
        if a.max_wines and len(wines) + len(new) > a.max_wines:
            continue
        for b in L["bottles"]:
            if b["key"] in new and b["key"] not in wines:
                wines[b["key"]] = dict(key=b["key"], vintage=b["vintage"], wine=b["wine"], size_ml=b["size_ml"])
                order.append(b["key"])
    # group by producer-ish token so one agent can reuse vertical pages
    order.sort(key=lambda k: (k.split("|")[1].split(" ")[-1], k.split("|")[1], k))
    bdir = DATA / "batches"
    bdir.mkdir(exist_ok=True)
    for f in bdir.glob("*.json"):
        f.unlink()
    for i in range(0, len(order), a.batch):
        (bdir / f"b{i // a.batch:02d}.json").write_text(json.dumps([wines[k] for k in order[i:i + a.batch]], indent=1))
    print(f"{len(cands)} candidate lots; {len(order)} wines to verify -> {len(list(bdir.glob('*.json')))} batches")


def cmd_score(a):
    lots = json.loads((DATA / f"{a.auction}_lots.json").read_text())
    chart_path = DATA / "rp_vintage_chart.json"
    chart = json.loads(chart_path.read_text()) if chart_path.exists() else None
    scored = score_lots(lots, load_cache(), factor=a.factor, target_discount=a.target,
                        max_per_btl=a.max_per_btl or None, rp_chart=chart, triage=load_triage())
    tri = load_triage()
    by_lot = {L["lot"]: L for L in lots}
    for r in scored:
        r["triage"] = triage_lot(by_lot[r["lot"]], tri, a.factor) if tri else None
    (DATA / f"{a.auction}_scored.json").write_text(json.dumps(scored, indent=1))
    cols = ["tier", "lot", "summary", "btl_equiv", "ask", "bids", "all_in", "all_in_per_btl", "retail_total",
            "retail_per_btl", "discount", "max_bid_for_target", "coverage", "confidence", "any_proxy",
            "risk_label", "url"]
    with open(DATA / f"{a.auction}_scored.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in scored:
            w.writerow(r)
    from collections import Counter
    print(Counter(r["tier"] for r in scored))


def cmd_export(a):
    from lldeals.export import export
    names = dict(x.split("=", 1) for x in a.auctions)
    n, m, skipped = export(names, DATA, ROOT / "out", a.factor, a.target, a.max_per_btl or None)
    print(f"exported {n} lots, {m} bottle lines -> out/lots.json, out/lines.json; over cap: {skipped}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("ingest"); x.add_argument("src"); x.add_argument("auction")
    x = s.add_parser("queue"); x.add_argument("auction"); x.add_argument("--max-age-days", type=int, default=14)
    x.add_argument("--batch", type=int, default=10); x.add_argument("--max-per-btl", type=float, default=None)
    x.add_argument("--factor", type=float, default=1.30)
    s.add_parser("merge")
    x = s.add_parser("export-new"); x.add_argument("--hours", type=float, default=18)
    x.add_argument("--out", default=str(DATA / "new_prices.json"))
    x = s.add_parser("add-price"); x.add_argument("key"); x.add_argument("retailer"); x.add_argument("price", type=float)
    x.add_argument("--stock", choices=["yes", "no", "unknown"], default="unknown"); x.add_argument("--url", default="")
    x.add_argument("--vintage", default="")
    x = s.add_parser("harvest"); x.add_argument("urls", nargs="+")
    x = s.add_parser("triage-queue"); x.add_argument("auctions", nargs="+"); x.add_argument("--batch", type=int, default=125)
    x.add_argument("--max-per-btl", type=float, default=DEFAULT_MAX_PER_BTL); x.add_argument("--factor", type=float, default=1.30)
    x = s.add_parser("candidates"); x.add_argument("auctions", nargs="+"); x.add_argument("--threshold", type=float, default=0.20)
    x.add_argument("--max-wines", type=int, default=0); x.add_argument("--batch", type=int, default=10)
    x.add_argument("--max-per-btl", type=float, default=DEFAULT_MAX_PER_BTL, help="all-in $/750ml cap; 0 = no cap")
    x.add_argument("--factor", type=float, default=1.30)
    x.add_argument("--max-age-days", type=int, default=14); x.add_argument("--keep-risky", action="store_true")
    x = s.add_parser("score"); x.add_argument("auction"); x.add_argument("--factor", type=float, default=1.30)
    x.add_argument("--target", type=float, default=0.30)
    x.add_argument("--max-per-btl", type=float, default=DEFAULT_MAX_PER_BTL, help="all-in $/750ml cap; 0 = no cap")
    x = s.add_parser("export"); x.add_argument("auctions", nargs="+", help="id=Display name")
    x.add_argument("--factor", type=float, default=1.30); x.add_argument("--target", type=float, default=0.30)
    x.add_argument("--max-per-btl", type=float, default=DEFAULT_MAX_PER_BTL)
    a = p.parse_args()
    {"ingest": cmd_ingest, "queue": cmd_queue, "merge": cmd_merge, "score": cmd_score,
     "candidates": cmd_candidates, "export": cmd_export, "harvest": cmd_harvest,
     "triage-queue": cmd_triage_queue, "add-price": cmd_add_price,
     "export-new": cmd_export_new}[a.cmd](a)
