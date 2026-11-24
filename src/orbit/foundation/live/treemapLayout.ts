import type { LiveHolding } from "./api";

export interface TreeBox {
  item: LiveHolding;
  x: number;
  y: number;
  w: number;
  h: number;
}

type TreemapEntry = { item: LiveHolding; val: number };

function _squarifyRow(rest: TreemapEntry[], total: number, span: number, side: number): TreemapEntry[] {
  let row: TreemapEntry[] = [];
  let best = Infinity;
  for (const candidate of rest) {
    const next = [...row, candidate];
    const sum = next.reduce((acc, entry) => acc + entry.val, 0);
    const len = (sum / total) * span;
    const worst = Math.max(...next.map((entry) => {
      const l2 = (entry.val / sum) * side;
      return Math.max(len / Math.max(l2, 1e-6), l2 / Math.max(len, 1e-6));
    }));
    if (worst > best) break;
    best = worst;
    row = next;
  }
  return row;
}

export function layoutTreemap(items: LiveHolding[], width: number, height: number): TreeBox[] {
  const positive = items
    .map((item) => ({ item, val: Math.max(0, Number(item.market_value ?? "0")) }))
    .filter((entry) => entry.val > 0)
    .sort((a, b) => b.val - a.val);
  const out: TreeBox[] = [];
  let rest = positive;
  let x = 0, y = 0, w = width, h = height;
  while (rest.length > 0) {
    const total = rest.reduce((sum, entry) => sum + entry.val, 0);
    if (total <= 0) break;
    const horiz = w >= h;
    const side = horiz ? h : w;
    const row = _squarifyRow(rest, total, horiz ? w : h, side);
    const sum = row.reduce((acc, entry) => acc + entry.val, 0);
    const len = (sum / total) * (horiz ? w : h);
    let offset = 0;
    for (const entry of row) {
      const l2 = (entry.val / sum) * side;
      out.push(horiz ? { item: entry.item, x, y: y + offset, w: len, h: l2 } : { item: entry.item, x: x + offset, y, w: l2, h: len });
      offset += l2;
    }
    if (horiz) { x += len; w -= len; } else { y += len; h -= len; }
    rest = rest.slice(row.length);
  }
  return out;
}
