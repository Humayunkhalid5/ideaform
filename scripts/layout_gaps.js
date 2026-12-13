// Paste into the browser console (or run from a test) on any IdeaForm page: lists every box
// that leaves empty space beside a taller neighbour in the same row, inside a stretched box
// (box taller than its content) or under a top-aligned one (row taller than the box).
// Returns [{gap, box, height}]; an empty list means the page has no such hole.
(function layoutGaps(limit = 48) {
  const out = [];
  const LEAF = new Set(["P", "SPAN", "A", "BUTTON", "svg", "IMG", "CANVAS", "TABLE", "LI", "H2", "H3", "PRE", "INPUT", "SELECT", "TEXTAREA"]);
  const contentBottom = (el) => {
    let bottom = -Infinity;
    const walk = (node) => {
      for (const child of node.children) {
        const r = child.getBoundingClientRect();
        if (r.height === 0 || getComputedStyle(child).position === "absolute") continue;
        if (child.children.length === 0 || LEAF.has(child.tagName)) bottom = Math.max(bottom, r.bottom);
        else walk(child);
      }
    };
    walk(el);
    return bottom;
  };
  const label = (el) => (el.querySelector("h2,h3,.t-sub,.t-label")?.textContent || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 60);
  for (const grid of document.querySelectorAll("main *")) {
    const style = getComputedStyle(grid);
    const isGrid = style.display === "grid" && style.gridTemplateColumns.split(" ").length > 1;
    const isRow = style.display === "flex" && style.flexDirection === "row" && grid.children.length > 1;
    if (!isGrid && !isRow) continue;
    const kids = [...grid.children].filter((c) => c.getBoundingClientRect().height > 60 && c.getBoundingClientRect().width > 160);
    const rows = new Map();
    for (const k of kids) {
      const top = Math.round(k.getBoundingClientRect().top);
      rows.set(top, [...(rows.get(top) || []), k]);
    }
    for (const row of rows.values()) {
      if (row.length < 2) continue;
      const rowBottom = Math.max(...row.map((k) => k.getBoundingClientRect().bottom));
      for (const k of row) {
        const r = k.getBoundingClientRect();
        const pad = parseFloat(getComputedStyle(k).paddingBottom) || 0;
        const cb = contentBottom(k);
        const inner = Number.isFinite(cb) ? r.bottom - pad - cb : 0;
        const gap = Math.round(Math.max(inner, 0) + (rowBottom - r.bottom));
        if (gap > limit) out.push({ gap, box: label(k), height: Math.round(r.height) });
      }
    }
  }
  return out;
})();
