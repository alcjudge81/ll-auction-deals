"""Load harvested lots (from the API harvester, the browser snippet, or a TSV) and parse them."""
from __future__ import annotations

import json
from pathlib import Path

from .parse import parse_lot

LOT_URL = "https://www.lelandlittle.com/items/{id}/"


def load_lots(path: str | Path) -> list[dict]:
    path = Path(path)
    lots = []
    if path.suffix == ".tsv":
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            lot, iid, ask, high, bids, desc = line.split("\t", 5)
            lots.append(dict(lot=int(lot), id=int(iid), ask=float(ask) if ask else None,
                             high=float(high) if high else None, bids=int(bids) if bids else 0,
                             desc=desc))
    else:
        data = json.loads(path.read_text())
        recs = data["lots"] if isinstance(data, dict) and "lots" in data else data
        for r in recs:
            lots.append(dict(lot=int(r["lot"]), id=int(r["id"]), ask=r.get("ask"), high=r.get("high"),
                             bids=r.get("bids") or 0, desc=r["desc"], title=r.get("title") or "", open=r.get("open"),
                             sold=r.get("sold"), passed=r.get("passed")))
    for L in lots:
        p = parse_lot(L["lot"], L["desc"])
        L["bottles"] = [b.to_dict() for b in p["bottles"]]
        L["unparsed"] = p["unparsed"]
        L["notes"] = p["notes"]
        L["url"] = LOT_URL.format(id=L["id"])
        L["btl_equiv"] = round(sum(b["btl_equiv"] for b in L["bottles"]), 3)
        L["n_wines"] = len({b["key"] for b in L["bottles"]})
        L["is_mixed"] = L["n_wines"] > 1
    return lots


def pricing_queue(lots: list[dict]) -> list[dict]:
    """One entry per unique wine (vintage + identity + bottle size) across all lots."""
    q: dict[str, dict] = {}
    for L in lots:
        for b in L["bottles"]:
            e = q.setdefault(b["key"], dict(key=b["key"], vintage=b["vintage"], wine=b["wine"],
                                            size_ml=b["size_ml"], bottles=0, lots=[]))
            e["bottles"] += b["qty"]
            if L["lot"] not in e["lots"]:
                e["lots"].append(L["lot"])
    return sorted(q.values(), key=lambda e: (e["wine"].lower(), e["vintage"], e["size_ml"]))
