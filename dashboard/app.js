
  window.llState = window.llState || { auction: '', max: null, min: null, hideRisk: false, exactOnly: false, sel: null, sortV: ['discount', -1], sortR: ['est_discount', -1] };
  const money = (v) => (v == null || v === '' ? '—' : d3.format('$,.0f')(+v));
  const money2 = (v) => (v == null || v === '' ? '—' : d3.format('$,.2f')(+v));
  const pct = (v) => (v == null || v === '' ? '—' : d3.format('.0f')(+v) + '%');

  dash.calc('summary', {
    inputs: ['lots'],
    title: 'Deal count',
    description: 'Verified lots at least 25% below retail, and all lots under the per-bottle cap.',
    fn: (lots) => [{
      good: lots.filter((r) => r.verified === 'yes' && r.discount != null && +r.discount >= 25).length,
      shown: lots.length,
    }],
  });

  window.llFilter = function (rows) {
    const s = window.llState;
    return rows.filter((r) =>
      (!s.auction || r.auction === s.auction) &&
      (s.max == null || (r.all_in_per_btl != null && +r.all_in_per_btl <= s.max)) &&
      (!s.hideRisk || !['high', 'severe'].includes(r.condition_risk)));
  };
  window.llSort = function (rows, key, dir) {
    return rows.slice().sort((a, b) => {
      const x = a[key], y = b[key];
      if (x == null || x === '') return 1;
      if (y == null || y === '') return -1;
      return (isNaN(+x) || isNaN(+y) ? String(x).localeCompare(String(y)) : (+x - +y)) * dir;
    });
  };
  window.llRedraw = function () { ['verified-rows', 'rough-rows', 'detail'].forEach((n) => dash.draw(n)); };

  // listeners only: set state, redraw
  document.querySelectorAll('#f-max').forEach((el) => el.addEventListener('input', () => { window.llState.max = el.value === '' ? null : +el.value; window.llRedraw(); }));
  document.querySelectorAll('#f-min').forEach((el) => el.addEventListener('input', () => { window.llState.min = el.value === '' ? null : +el.value; window.llRedraw(); }));
  document.querySelectorAll('#f-risk').forEach((el) => el.addEventListener('change', () => { window.llState.hideRisk = el.checked; window.llRedraw(); }));
  document.querySelectorAll('#f-proxy').forEach((el) => el.addEventListener('change', () => { window.llState.exactOnly = el.checked; window.llRedraw(); }));
  document.querySelectorAll('#verified th[data-sort]').forEach((th) => th.addEventListener('click', () => {
    const k = th.getAttribute('data-sort'); const s = window.llState.sortV;
    window.llState.sortV = [k, s[0] === k ? -s[1] : -1]; dash.draw('verified-rows');
  }));
  document.querySelectorAll('#rough th[data-sort]').forEach((th) => th.addEventListener('click', () => {
    const k = th.getAttribute('data-sort'); const s = window.llState.sortR;
    window.llState.sortR = [k, s[0] === k ? -s[1] : -1]; dash.draw('rough-rows');
  }));



  function fill(el, v) { el.textContent = v; }
  dash.draw('n-good', (el) => { const d = dash.data('summary'); if (d.status !== 'loading') el.classList.remove('dash-skeleton'); el.textContent = d.status === 'ok' ? String(d.data[0].good) : '—'; });
  dash.draw('n-shown', (el) => { const d = dash.data('summary'); if (d.status !== 'loading') el.classList.remove('dash-skeleton'); el.textContent = d.status === 'ok' ? String(d.data[0].shown) : '—'; });

  dash.draw('auction-select', (sel) => {
    const d = dash.data('lots');
    const names = d.status === 'ok' ? [...new Set(d.data.map((r) => r.auction))] : [];
    sel.replaceChildren(new Option('All auctions', ''), ...names.map((n) => new Option(n, n)));
    sel.value = window.llState.auction || '';
    sel.onchange = () => { window.llState.auction = sel.value; window.llRedraw(); };
  });

  function link(href, text) {
    const a = document.createElement('a');
    if (/^https?:\/\//.test(href || '')) { a.href = href; a.target = '_blank'; a.rel = 'noopener'; a.textContent = text; return a; }
    const s = document.createElement('span'); s.textContent = text; return s;
  }
  function td(text, cls) { const c = document.createElement('td'); if (cls) c.className = cls; if (text instanceof Node) c.append(text); else c.textContent = text; return c; }
  function pill(text, cls) { const s = document.createElement('span'); s.className = 'pill ' + cls; s.textContent = text; return s; }

  dash.draw('verified-rows', (tb) => {
    const d = dash.data('lots');
    const s = window.llState;
    if (d.status !== 'ok') { tb.replaceChildren(); const tr = tb.insertRow(); const c = tr.insertCell(); c.colSpan = 12; c.className = 'empty'; c.textContent = d.status === 'error' ? 'The lot data failed to load.' : 'Loading…'; return; }
    let rows = window.llFilter(d.data).filter((r) => r.verified === 'yes');
    if (s.min != null) rows = rows.filter((r) => r.discount != null && +r.discount >= s.min);
    if (s.exactOnly) rows = rows.filter((r) => r.proxy !== 'yes');
    rows = window.llSort(rows, s.sortV[0], s.sortV[1]);
    tb.replaceChildren();
    if (!rows.length) { const tr = tb.insertRow(); const c = tr.insertCell(); c.colSpan = 12; c.className = 'empty'; c.textContent = 'No verified lots match these filters.'; return; }
    for (const r of rows) {
      const tr = document.createElement('tr'); tr.className = 'row' + (s.sel === r.lot_id ? ' sel' : ''); tr.setAttribute('data-key', encodeURIComponent(r.lot_id));
      tr.append(td(link(r.url, String(r.lot))), td(r.wine, 'wine'), td(r.rp_vintage || '—'), td(String(r.bottles), 'n'), td(money(r.ask), 'n'),
        td(money2(r.all_in_per_btl), 'n'), td(money2(r.retail_per_btl), 'n'), td(pct(r.discount), 'n'), td(money(r.max_bid), 'n'),
        td(pill(r.tier, 't-' + String(r.tier).split(' ')[0])), td(r.confidence + (r.proxy === 'yes' ? ' · fallback price' : '') + (+r.coverage < 100 ? ` · ${r.coverage}% priced at a retailer` : '') + (+r.estimated > 0 ? ` · ${r.estimated}% rough estimate` : '')),
        td(r.condition_risk === 'none' ? '—' : r.condition_risk, 'risk-' + r.condition_risk));
      tr.addEventListener('click', (e) => { if (e.target.closest('a')) return; window.llState.sel = r.lot_id; window.llRedraw(); });
      tb.append(tr);
    }
  });

  dash.draw('rough-rows', (tb) => {
    const d = dash.data('lots');
    const s = window.llState;
    if (d.status !== 'ok') { tb.replaceChildren(); const tr = tb.insertRow(); const c = tr.insertCell(); c.colSpan = 9; c.className = 'empty'; c.textContent = d.status === 'error' ? 'The lot data failed to load.' : 'Loading…'; return; }
    let rows = window.llFilter(d.data).filter((r) => r.verified !== 'yes');
    if (s.min != null) rows = rows.filter((r) => r.est_discount != null && +r.est_discount >= s.min);
    rows = window.llSort(rows, s.sortR[0], s.sortR[1]);
    tb.replaceChildren();
    if (!rows.length) { const tr = tb.insertRow(); const c = tr.insertCell(); c.colSpan = 9; c.className = 'empty'; c.textContent = 'Every lot that matches these filters has been verified.'; return; }
    for (const r of rows) {
      const tr = document.createElement('tr'); tr.className = 'row' + (s.sel === r.lot_id ? ' sel' : ''); tr.setAttribute('data-key', encodeURIComponent(r.lot_id));
      tr.append(td(link(r.url, String(r.lot))), td(r.wine, 'wine'), td(r.rp_vintage || '—'), td(String(r.bottles), 'n'), td(money(r.ask), 'n'), td(money2(r.all_in_per_btl), 'n'),
        td(r.est_low == null ? '—' : `${money(r.est_low)}–${money(r.est_high)}`, 'n'), td(pct(r.est_discount), 'n'),
        td(r.condition_risk === 'none' ? '—' : r.condition_risk, 'risk-' + r.condition_risk));
      tr.addEventListener('click', (e) => { if (e.target.closest('a')) return; window.llState.sel = r.lot_id; window.llRedraw(); });
      tb.append(tr);
    }
  });

  dash.draw('detail', (box) => {
    const s = window.llState;
    const L = dash.data('lines'), T = dash.data('lots');
    box.replaceChildren();
    if (!s.sel) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = 'Click any lot above to see each bottle, its condition notes and where the retail price came from.'; box.append(p); return; }
    if (L.status !== 'ok' || T.status !== 'ok') { box.textContent = '—'; return; }
    const lot = T.data.find((r) => r.lot_id === s.sel);
    const h = document.createElement('h3'); h.append(link(lot && lot.url, `Lot ${lot ? lot.lot : ''}`), document.createTextNode(` · ${lot ? lot.auction : ''}`)); box.append(h);
    if (lot && lot.condition_notes) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = 'Condition flags: ' + lot.condition_notes; box.append(p); }
    const wrap = document.createElement('div'); wrap.className = 'tw';
    const t = document.createElement('table'); t.setAttribute('data-source', 'lines'); t.setAttribute('data-row-key', 'line_id');
    const head = t.createTHead().insertRow();
    [['vintage', 'Vintage'], ['rp_vintage', 'Vintage (RP)'], ['wine', 'Wine (from Lot Details)'], ['qty', 'Qty'], ['size_ml', 'ml'], ['condition', 'Condition'], ['retail_per_750', 'Retail /750ml'], ['retailer', 'Source'], ['basis', 'Price basis'], ['exact_vintage_price', 'This vintage (context)'], ['confidence', 'Confidence'], ['price_notes', 'Notes']]
      .forEach(([f, l]) => { const th = document.createElement('th'); th.setAttribute('data-field', f); th.textContent = l; if (['qty', 'size_ml', 'retail_per_750'].includes(f)) th.className = 'n'; head.append(th); });
    const tb = t.createTBody();
    for (const ln of L.data.filter((x) => x.lot_id === s.sel)) {
      const tr = document.createElement('tr'); tr.setAttribute('data-key', encodeURIComponent(ln.line_id));
      tr.append(td(ln.vintage), td(ln.rp_vintage || '—'), td(ln.wine, 'wine'), td(String(ln.qty), 'n'), td(String(ln.size_ml), 'n'), td(ln.condition || '—'),
        td(money2(ln.retail_per_750), 'n'), td(ln.retailer ? link(ln.retail_url, ln.retailer) : '—'), td(ln.basis || '—'), td(ln.exact_vintage_price || '—'), td(ln.confidence || '—'), td(ln.price_notes || ''));
      tb.append(tr);
    }
    wrap.append(t); box.append(wrap);
  });

