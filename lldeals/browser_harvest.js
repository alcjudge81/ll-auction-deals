// Fallback harvester: run with the built-in browser's javascript tool while a
// lelandlittle.com page is open (same origin, so the site's own API answers).
// Set AUCTION_PATH, run, then read window.__LL_TSV in slices (e.g. .slice(0, 30000)).
// TSV columns: lot, item_id, asking_bid, high_bid, bid_count, lot_details (lines joined by " || ").
// Long critic quotes are reduced to "[RPWA 100]" to save space.
const AUCTION_PATH = '/auction/fine-wine-auction/265929/';
async function post(ep, body) {
  const r = await fetch('/api/' + ep + '/', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({...body, context: body.action})});
  return r.json();
}
const html = await (await fetch(AUCTION_PATH)).text();
const ids = [...new Set([...html.matchAll(/\/items\/(\d+)\//g)].map(m => +m[1]))];
const rows = [];
for (let i = 0; i < ids.length; i += 60) {
  const part = ids.slice(i, i + 60);
  const [it, bs] = await Promise.all([
    post('item', {action: 'get_items', item_ids: part}),
    post('item/current-bid', {action: 'get_bidding_statuses', item_ids: part})]);
  for (const id of part) {
    const x = it.payload.items['ITEMID_' + id]; const b = (bs.payload.bidding_statuses || {})['ITEMID_' + id] || {};
    if (!x) continue;
    const lines = (x.description || '').replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '')
      .split('\n').map(s => s.trim()).filter(Boolean)
      .filter(l => !/^The (buyer|purchaser) acknowledges/i.test(l))
      .map(l => { const q = l.match(/^".*"\s*\((\d+\+?)\s*pts?\s*([A-Za-z/]+)\)\s*$/s); return q ? `[${q[2]} ${q[1]}]` : l; });
    rows.push([x.lotnumber, id, b.current_asking_bid ?? '', b.current_high_bid_amount ?? '', x.bid_count ?? 0, lines.join(' || ')].join('\t'));
  }
}
window.__LL_TSV = rows.join('\n');
({lots: rows.length, chars: window.__LL_TSV.length})
