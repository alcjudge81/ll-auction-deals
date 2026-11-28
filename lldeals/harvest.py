"""Harvest every lot of a Leland Little auction through the site's own JSON API.

Needs network access to www.lelandlittle.com (add it to the claude.ai domain
allowlist). If it isn't reachable, use browser_harvest.js in the built-in browser.

Endpoints, all POST with a JSON body and no login needed:
  /api/item/              {"action":"get_items", "item_ids":[...]}          -> description (Lot Details), lot no., bid count, BP
  /api/item/current-bid/  {"action":"get_bidding_statuses", "item_ids":[...]} -> asking bid, high bid, open/sold/passed
Item ids are read from the auction page HTML (/items/<id>/ links).
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone

import requests

BASE = "https://www.lelandlittle.com"
UA = {"User-Agent": "Mozilla/5.0 (personal auction research)", "Content-Type": "application/json"}


def _post(ep: str, body: dict) -> dict:
    r = requests.post(f"{BASE}/api/{ep}/", json={**body, "context": body["action"]}, headers=UA, timeout=30)
    r.raise_for_status()
    return r.json()


def clean_desc(html: str) -> str:
    html = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    html = re.sub(r"<[^>]+>", "", html)
    return "\n".join(l.strip() for l in html.split("\n") if l.strip())


def harvest(auction_url: str, chunk: int = 60) -> dict:
    path = re.sub(r"^https?://[^/]+", "", auction_url)
    html = requests.get(BASE + path, headers={"User-Agent": UA["User-Agent"]}, timeout=30).text
    ids = list(dict.fromkeys(int(m) for m in re.findall(r"/items/(\d+)/", html)))
    lots = []
    for i in range(0, len(ids), chunk):
        part = ids[i:i + chunk]
        items = _post("item", {"action": "get_items", "item_ids": part})["payload"]["items"]
        stats = _post("item/current-bid", {"action": "get_bidding_statuses", "item_ids": part})["payload"].get("bidding_statuses", {})
        for iid in part:
            x, b = items.get(f"ITEMID_{iid}"), stats.get(f"ITEMID_{iid}", {})
            if not x:
                continue
            lots.append(dict(
                lot=x["lotnumber"], id=iid, title=x.get("lead"), category=x.get("category_name"),
                desc=clean_desc(x.get("description", "")), ask=b.get("current_asking_bid"),
                high=b.get("current_high_bid_amount"), bids=x.get("bid_count") or 0,
                start=x.get("start_price"), buyers_premium=x.get("buyers_premium"),
                open=b.get("is_bidding_open"), sold=b.get("has_sold"), passed=b.get("has_passed"),
                end=x.get("bidding_end_date"), auction=x.get("auction_name")))
        time.sleep(0.5)
    return dict(auction_url=auction_url, harvested_at=datetime.now(timezone.utc).isoformat(), lots=lots)


def refresh_bids(lots: list[dict], chunk: int = 60) -> list[dict]:
    """Day-of refresh: update asking/high/bids without re-reading descriptions."""
    by_id = {l["id"]: l for l in lots}
    ids = list(by_id)
    for i in range(0, len(ids), chunk):
        part = ids[i:i + chunk]
        stats = _post("item/current-bid", {"action": "get_bidding_statuses", "item_ids": part})["payload"].get("bidding_statuses", {})
        for iid in part:
            b = stats.get(f"ITEMID_{iid}", {})
            if b:
                by_id[iid].update(ask=b.get("current_asking_bid"), high=b.get("current_high_bid_amount"),
                                  bids=int(re.sub(r"\D", "", b.get("display_bid_count") or "0") or 0),
                                  open=b.get("is_bidding_open"), sold=b.get("has_sold"), passed=b.get("has_passed"))
    return lots


if __name__ == "__main__":
    url, out = sys.argv[1], sys.argv[2]
    data = harvest(url)
    json.dump(data, open(out, "w"), indent=1)
    print(f"{len(data['lots'])} lots -> {out}")
