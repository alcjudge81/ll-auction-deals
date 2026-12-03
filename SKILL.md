---
name: leland-little-deals
description: Find good-value lots in a Leland Little wine or spirits auction by checking current bids against verified US retail prices. Use when Alex shares a lelandlittle.com auction link or asks to run, rerun or schedule the deal finder.
---

# Leland Little deal finder

Finds lots in a Leland Little (lelandlittle.com) auction that are well below the lowest
trustworthy US retail price, at the current asking bid. Wine first; spirits are supported
but less reliable. The output is the "Leland Little deal finder" dashboard and a short
chat summary.

## Inputs and defaults (Alex can override any of them per run)

- **Auction URL(s)**, e.g. `https://www.lelandlittle.com/auction/fine-wine-auction/265929/`.
- **Max cost per 750ml, all-in: $80** (`--max-per-btl`). Lots above this at the current
  asking bid are skipped entirely. **Every price is normalised to per 750ml**: a magnum
  counts as two bottles and a half bottle as half of one.
- **All-in factor: 1.30 × asking bid.** That is the 20% buyer's premium on LelandLittle.com,
  about 7.5% Orange County NC tax (all alcohol is picked up in Hillsborough), and a buffer.
  Add 3.5% if he pays by card.
- **Target discount for "max bid": 30%.**
- **Verification budget: about 40-50 wines per run** (`--max-wines 45`). A run (one turn)
  gets 200 WebSearch calls in total, shared by every agent, and WebFetch has a similar
  ceiling. The cache carries prices forward, so each run only prices what's new.

## Hard rules

- Identify what is in a lot **only from the Lot Details text** (the API `description`
  field), never from the lot title or images. The parser does this.
- The retail benchmark is the **current release** of the same wine and size: the lowest
  price at a trustworthy, in-stock US retailer for its most recent vintage(s). Alex prefers
  it because current-release pricing is widely listed and reliable, while old-vintage
  listings are thin and idiosyncratic. Exact-vintage prices are recorded and shown as
  context, not as the benchmark. Wine-Searcher averages, Vivino, CellarTracker and auction
  results are never the benchmark. Only when no current release exists: the exact vintage
  in stock, then flagged fallbacks (neighbouring vintage, sold-out listing, winery release).
- Only create scheduled tasks for **auctions Alex names**. Never pick auctions on your own.
- Never bid, register or sign in on Leland Little. This tool only reads.

## Setup (every run starts in a fresh workspace)

The code and caches live in the **public** repo `alcjudge81/ll-auction-deals`. Clone it with
`git clone --depth 1 https://github.com/alcjudge81/ll-auction-deals` (no special access is
needed to read it). Saving back to the repo needs push access:

- **In a chat:** attach it with add_repo (`owner: alcjudge81`, `repo: ll-auction-deals`,
  `access: push`) before cloning, so you can push the cache at the end.
- **In a scheduled run:** you can't attach repos or push. Don't try. Hand the new prices
  off through Google Drive instead (step 8).

**Drive folder:** every file this skill saves to Google Drive goes in the folder
**Wine Auctions** (id `1aDYY9Z8I7jPpG3FvIcGEDKms3bWYLiGI`; pass it as `parentId`). If that id
is gone, search for a folder titled "Wine Auctions" and create it in My Drive if missing.

Then, before step 1, **pull in prices that earlier scheduled runs left in Drive**: search
`parentId = '1aDYY9Z8I7jPpG3FvIcGEDKms3bWYLiGI' and title contains 'll-deals-new-prices'`.
For each one, `download_file_content`, decode it, and save it as
`data/prices/drive_<file title>.json`. `python run.py merge` (step 3) folds them into the
cache, and it never replaces a newer price with an older one. That way a scheduled run
benefits from prices found by earlier scheduled runs, even before they reach the repo.

The domain `www.lelandlittle.com` must be on the claude.ai allowlist (it is). Python needs
only `requests`.

## Steps

All commands run from the repo root. `<ids>` are the numeric auction ids at the end of each
URL.

1. **Harvest and parse** (about a minute per auction; always harvest fresh, because the
   cap filter in steps 2-3 uses the current asking bids):
   `python run.py harvest <url> [<url> ...]`
   This pulls every lot's Lot Details, asking bid, high bid and bid count from Leland
   Little's JSON API and parses each line (vintage, wine, quantity, size, fill/ullage,
   cork and label codes, and condition risk). Fix any `UNPARSED` lines it prints before
   going on.
2. **Triage (cheap, no web):** `python run.py triage-queue <ids>`. For each batch file in
   `data/triage_in/`, launch one background general-purpose agent: "Read
   prompts/triage_agent.md and follow it exactly. Input: data/triage_in/tNN.json. Output:
   data/triage_out/tNN.json." Pass `--max-per-btl` if Alex set a different cap: lots already
   over the cap at the current asking bid are skipped (asks only rise, so they can never come
   back under it). Wines already in `data/triage_cache.json` are skipped too, so repeat runs
   cost almost nothing here. Wait for every agent to finish.
3. **Pick candidates:** `python run.py merge` (folds triage into the cache), then
   `python run.py candidates <ids> --max-per-btl 80 --threshold 0.20 --max-wines 45`.
   This keeps lots under the cap whose rough estimate says they could be 20% or more below
   retail. It drops wines already priced in the last 14 days (or tried and not found in the last
   2 days) and writes batches of 10 to `data/batches/`. Candidates are ranked by rough
   estimated discount, so the most promising lots get verified first.
4. **Verify retail prices:** launch one background general-purpose agent per batch:
   "Read prompts/pricing_agent.md and follow it exactly. Input: data/batches/bNN.json.
   Output: data/prices/bNN.json." Run **at most 5 at a time**, because they share the
   200-search budget. When all have finished, run `python run.py merge`. If an agent ran
   out of searches, its unpriced wines get picked up next run, since they aren't cached.
5. **Cross-check wine.com and Total Wine yourself (shortlist only).** Agents' searches return
   only titles and links, but yours include page text, which often shows the wine.com
   price and "Sold Out" status and sometimes the Total Wine price. Run a first `score`
   (step 6). Then, for the wines in the top ~10 Strong/Good lots, run one WebSearch each
   with `allowed_domains: ["wine.com","totalwine.com"]` and query
   `"<producer> <cuvée> <vintage>"`. For an exact wine, vintage and size match, record it:
   `python run.py add-price "<key>" "wine.com" <price> --stock yes|no|unknown --url <url>`.
   A lower in-stock price becomes the benchmark, and a sold-out one is kept as a reference.
   **Stop early:** do the first 3 searches. If none of them shows a price in its page text
   (only titles and links, which is what scheduled runs usually get), skip the rest of this
   step and say so in one line of the report.
   These extracts are cached copies of unknown age, and Total Wine prices vary by store.
6. **Score and export:** for each id, `python run.py score <id> --max-per-btl 80`, then
   `python run.py export "<id>=<Short name (date)>" ... --max-per-btl 80`. This writes
   `out/lots.json` and `out/lines.json`.
7. **Update the dashboard** (Data artifact "Leland Little deal finder", slug
   `164d2a51-c631-4517-99c9-12cf83eb28e7`): upload_asset both files, then db_write `update`
   on `datasets/lots` and `datasets/lines` with the new `source.url` and
   `updated: {at, by}` (read each first for `ifVersion`). Then read
   `data/users/<id from db_whoami>/check` and `runs` and fix anything that failed. If the
   artifact tools aren't available in this session, skip this step and say so in the report.
8. **Save the new prices.**
   - **If you can push** (a chat with the repo attached): commit `data/price_cache.json` and
     `data/triage_cache.json` (not the harvest files) and push. If you merged any Drive
     files in this run, they are now in the repo, so trash those Drive files.
   - **If you can't push** (a scheduled run, or the push fails): run
     `python run.py export-new --hours 18 --out data/new_prices.json` and upload that file
     to the Wine Auctions folder in Google Drive with `create_file` (`parentId` above): title
     `ll-deals-new-prices-<YYYY-MM-DD>-<auction id>.json`, `contentMimeType`
     `application/json`, `disableConversionToGoogleType: true`, and `base64Content` set to
     a file reference (`sha256:<hex>:<absolute path>`; get the hex with `sha256sum`). Say
     in your report that new prices are waiting in Drive.
9. **Report in chat:** the top 5-10 lots by % below retail with Strong or Good verdicts, plus any
   Partial lot that would rank among them (say which bottles are estimated):
   lot number and link, wine, all-in per 750ml, retail per 750ml, % below, max bid, and any
   condition or fallback-price caveat. End with the dashboard link card.

## Saving Drive prices to the repo (when Alex asks)

When Alex asks to "save" or "merge" the new Leland Little prices into the repo, in a chat:
attach and clone the repo with push access, pull in the Drive files as in Setup, run
`python run.py merge`, commit and push `data/price_cache.json`, then trash the merged Drive
files and say how many prices were added.

## Reruns during an auction

Bids change much faster than retail prices. A rerun on auction morning or mid-auction is
steps 1, 3 (only new candidates get priced, from the cache), 4 if there are any batches,
then 5-9. Usually that takes a few minutes.

## Scheduling (only for auctions Alex names)

When Alex asks to schedule an auction, create two scheduled tasks with create_trigger:
11:50pm ET the night before (the heavy run) and 5:00am ET the morning of (the light
bid-refresh run; Leland Little auctions open at 10am ET). Overnight times keep the runs
out of Alex's daytime session limit, and they run in the cloud, so his computer can be
off (`requires_local_device` false). Each prompt is: "Run the leland-little-deals skill for <url>
with max $<cap> per 750ml, update the dashboard, and post the top deals." Confirm the
times and the cap with him first.

## Interpreting condition codes

These follow Leland Little's Alcohol Terms Index. Fill: into neck / bn / ts are fine;
vhs is minor; hs is moderate when young (fine past ~25 years); htms or ms is high; ls is
severe. Burgundy-style bottles use cm of ullage: 3cm or less is normal, over 7.5cm is risky.
`sos` (seepage) and `pc` (protruding cork) suggest heat damage. Label codes (bsl, snl,
etc.) are cosmetic. Risk is flagged on the dashboard; it is not priced in.

## Robert Parker vintage chart (older wines)

`data/rp_vintage_chart.json` holds the Wine Advocate vintage chart (57 regions, 1970 onward),
parsed from RPWA's printable PDF. `score` looks up each bottle's region and vintage and shows
the rating (e.g. "96R") in the **Vintage (RP)** column of the dashboard and in the lot detail.

- It rates a region's year, not the wine, so it is context only and never changes the
  retail benchmark or the max bid.
- A rating ending in **C** ("caution, may be too old") raises that bottle's condition risk
  to high, so a cheap lot of a faded vintage lands in "Risky condition" instead of "Strong".
- Region matching is keyword-based (`REGION_RULES` in `lldeals/rp_chart.py`: appellation,
  then famous producers). Bottles with no match show "—". When you discuss a lot, mention
  the rating for older vintages, especially a C or a weak score in a strong-priced lot.
- Refresh once a year: Alex downloads the PDF from robertparker.com/vintage-chart
  ("Print") and attaches it, then run
  `python -m lldeals.rp_chart build <pdf> data/rp_vintage_chart.json`, spot-check a few
  known cells (Pomerol 1989 = 96R, Barolo 2010 = 98T), commit and push. The copy in the
  repo was generated Oct 3, 2024 and covers 1970-2023. Don't try to fetch the chart from
  robertparker.com's API.

## Known limits

- wine.com, totalwine.com and K&L block automated access (robots rules, 403s or a CAPTCHA).
  wine.com and Total Wine prices come only from search-result page text (step 5), which
  shows a price for some wines but not all. K&L pages load intermittently. Google's own
  results (with price and stock) can't be queried from here.
  Benchmark Wine Group, Saratoga, Flatiron, JJ Buckley, Total Wine Concierge, Wine Access
  and many shops load fine. Never try to get around a CAPTCHA.
- Rough triage estimates are leads, not prices. The dashboard shows them separately.
- Mixed lots are priced line by line. A bottle with no retailer listing is never valued at
  zero: `score` falls back to the low end of its triage estimate (flagged "rough estimate"),
  and the lot is "Partial". If a bottle has no estimate either, the lot's % below and max bid
  are left blank. In reports, list Partial lots whose estimated bottles are the valuable ones
  (e.g. a grand cru alongside village wine) and say which bottles are estimated.
