import sys, json
sys.path.insert(0, "/home/claude/ll-deals")
from lldeals.parse import parse_lot

cases = {
    8001: "Vintage 1961, Chateau Calon-Segur, St. Estephe, hs, lbsl, snl, sdc, scc (1 750 ml)",
    8329: "Vintage 1992, Meursault, Hospices de Beaune, Premier Cru, Genevrieres, Cuvee Baudot, Louis Jadot, 3-1.5cm, 2-2cm, 2-2.5cm, 1-3cm, 4lbsl, 3snl, 4sdc, 1spc, 4scc (8 750 ml)",
    9057: "Vintage 1994, Chateau Mouton Rothschild, Pauillac, 1 into neck, 1bn, 2 original tissue (2 750 ml)",
    9081: "Vintage 2019, Chateau Lafleur, Pomerol, into neck, wxc, owc (1 3 L)",
    9096: "Vintage 2013, La Peira, Deusyls de Peira, Pays d'Herault, 6bn, owc (6 )",
    9101: "Vintage 1988, Gaja, Sperss, Barolo, into neck, lbsl, signed/inscribed label (1 3 L)",
    9277: "NV, Veuve Clicquot, Brut, Champagne, 6 fills above bottom of foil (6 750 ml)",
    9006: "Vintage 1982, Chateau Prieure-Lichine, Margaux, 8 into neck, 8bsl, 7snl, 3snc, 5sdc, 1scc, owc (8 750 ml)",
    9999: "Vintage 2021, Riesling Kabinett, Niedermenniger Im Kleinschock, Hofgut Falkenstein, 0.5cm (1 750 ml)\nVintage 2021, Riesling Kabinett, Trocken, Niedermenniger Herrenberg, Hofgut Falkenstein, 2-0.5cm (2 750 ml)",
    9015: 'Vintage 1989, Chateau La Mission Haut Brion, Pessac-Leognan, bn (1 750 ml)\n"Both La Mission-Haut-Brion and Haut-Brion hit home runs..."(100pts RPWA)',
    1001: "The buyer acknowledges that he/she is acting within compliance... || NV, L. De Salignac & Co. 50 Years Old Napoleon Cognac, 40%, thought to be 1960s/1970s bottling, htms, sealed, ocb with handwriting on box (1 4/5 Quart)",
    1004: "NV, Chartreuse Green V.E.P. Liqueur Fabriquée par Les Pères Chartreux, France, 54%, 4.5cm, wax sealed (1 1 L)",
    1003: "NV, L'Encantada L'Esprit Armagnac, Domaine Le Freche 1987 Bas Armaganc, Cask Strength, Aged 32 Years in Oak Cask, France, 42.7%, distilled 1987, bottle no. 039 of 220, exclusively bottled for Prav Saraff, vts, sealed, wxc (1 750 ml)",
}
for lot, d in cases.items():
    r = parse_lot(lot, d)
    for b in r["bottles"]:
        print(lot, "|", b.vintage, "|", b.wine, "| qty", b.qty, "size", b.size_ml, "beq", b.btl_equiv,
              "| fills", b.fills, "| cm", b.ullage_cm, "| codes", [(n, c) for n, c, _ in b.codes],
              "| other", b.other_notes, "| risk", b.risk, b.risk_notes, "| scores", b.scores, "| assumed", b.size_assumed)
    if r["unparsed"] or r["notes"]:
        print("   unparsed:", r["unparsed"], "notes:", [n[:40] for n in r["notes"]])
