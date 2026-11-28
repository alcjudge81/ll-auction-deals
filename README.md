# Leland Little deal finder

Finds lots in Leland Little wine and spirits auctions that are well below the lowest
trustworthy US retail price at the current asking bid.

Pipeline: `harvest` (Leland Little JSON API) → `parse` (Lot Details only) → triage
(knowledge-only price ranges, cached) → `candidates` (under the $/750ml cap and plausibly
cheap) → pricing agents (verified retail, cached 14 days) → `score` → `export` → dashboard.

See `SKILL.md` for the full run procedure, and `prompts/` for the agent instructions.

    python run.py harvest https://www.lelandlittle.com/auction/fine-wine-auction/265929/
    python run.py triage-queue 265929        # then run triage agents
    python run.py merge
    python run.py candidates 265929 --max-per-btl 80 --max-wines 50   # then pricing agents
    python run.py merge
    python run.py score 265929 --max-per-btl 80
    python run.py export "265929=Fine Wine (Dec 3)" --max-per-btl 80
