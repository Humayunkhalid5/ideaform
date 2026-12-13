"use client";

import { Children, isValidElement, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

const QUERY = { md: "(min-width: 768px)", lg: "(min-width: 1024px)", xl: "(min-width: 1280px)" } as const;

/** Split item heights into two columns as evenly as possible; returns the column of each item. */
function split(heights: number[]): number[] {
  const n = heights.length;
  if (n <= 16) {
    // few items: try every split (the first item always opens the left column)
    const sum = heights.reduce((a, b) => a + b, 0);
    let best = 0;
    let bestGap = Infinity;
    for (let mask = 0; mask < 1 << n; mask += 2) {
      let right = 0;
      for (let i = 0; i < n; i++) if (mask & (1 << i)) right += heights[i];
      const gap = Math.abs(sum - 2 * right);
      if (gap < bestGap) {
        bestGap = gap;
        best = mask;
      }
    }
    return heights.map((_, i) => (best & (1 << i) ? 1 : 0));
  }
  // many items: tallest first into the shorter column
  const side = new Array<number>(n).fill(0);
  const total = [0, 0];
  [...heights.keys()]
    .sort((a, b) => heights[b] - heights[a])
    .forEach((i) => {
      const c = total[0] <= total[1] ? 0 : 1;
      side[i] = c;
      total[c] += heights[i];
    });
  return side;
}

/** Larger than this, the two columns are not "level": a short side would leave a visible hole. */
const MAX_GAP = 48;

function columnGap(heights: number[], side: number[], gapPx: number): number {
  const total = [0, 0];
  const count = [0, 0];
  heights.forEach((h, i) => {
    total[side[i]] += h;
    count[side[i]] += 1;
  });
  const [a, b] = [0, 1].map((c) => total[c] + Math.max(0, count[c] - 1) * gapPx);
  return Math.abs(a - b);
}

/**
 * Where every item goes: a column (0 or 1), or full width under both columns (2).
 * Some sets cannot end level in two columns (three cards of the same height, one card much
 * taller than the rest). Then the last card goes full width below them, and when only one
 * card would be left in the columns, every card goes full width: a stack has no holes.
 */
function plan(heights: number[], gapPx: number): number[] {
  const side = split(heights);
  const gap = columnGap(heights, side, gapPx);
  if (gap <= MAX_GAP || heights.length < 2) return side;
  if (heights.length === 2) return [2, 2];
  const rest = heights.slice(0, -1);
  const restSide = split(rest);
  if (columnGap(rest, restSide, gapPx) < gap) {
    return rest.length === 1 ? [2, 2] : [...restSide, 2];
  }
  return side;
}

/**
 * Cards of different heights in two columns that end level, without CSS columns (which clip and
 * overlap animated cards in Chrome) and without grid rows (which leave holes beside short cards).
 * Each item keeps its order within its column. Below the breakpoint it is one column, in order.
 */
export function BalancedColumns({
  children,
  from = "lg",
  gap = "gap-4",
  className,
}: {
  children: ReactNode;
  from?: keyof typeof QUERY;
  gap?: string;
  className?: string;
}) {
  const items = Children.toArray(children).filter(isValidElement);
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  const [heights, setHeights] = useState<number[] | null>(null);
  const signature = items.map((item) => String(item.key)).join("|");

  // before paint, so a wide screen never shows the one-column layout first
  useLayoutEffect(() => {
    const media = window.matchMedia(QUERY[from]);
    const update = () => {
      setWide(media.matches);
      setHeights(null);
    };
    update();
    media.addEventListener("change", update);
    window.addEventListener("resize", update);
    return () => {
      media.removeEventListener("change", update);
      window.removeEventListener("resize", update);
    };
  }, [from]);

  // new content: measure again (before paint, so nothing visibly jumps)
  useLayoutEffect(() => {
    setHeights(null);
  }, [signature]);

  useLayoutEffect(() => {
    if (!wide || heights || !box.current) return;
    const cells = box.current.querySelectorAll<HTMLElement>("[data-cell]");
    if (cells.length !== items.length) return;
    const sizes = new Array<number>(items.length).fill(0);
    cells.forEach((cell) => {
      sizes[Number(cell.dataset.cell)] = cell.getBoundingClientRect().height;
    });
    setHeights(sizes);
  }, [wide, heights, items.length]);

  // a card that grows or shrinks later (its own data lands, a section opens, text wraps
  // differently) splits the columns again, so they never drift apart and leave a hole
  useLayoutEffect(() => {
    if (!wide || !heights || !box.current || typeof ResizeObserver === "undefined") return;
    const cells = Array.from(box.current.querySelectorAll<HTMLElement>("[data-cell]"));
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const sizes = [...heights];
        cells.forEach((cell) => {
          // a full-width card is wider, so shorter: its column height stays the one measured
          if (cell.dataset.full === "1") return;
          const i = Number(cell.dataset.cell);
          const h = cell.getBoundingClientRect().height;
          // a stretched card is taller than its content on purpose: only outgrowing the row counts
          if (cell.dataset.stretch) {
            if (h > Number(cell.dataset.stretch) + 4) sizes[i] = h;
            return;
          }
          sizes[i] = h;
        });
        // only a real change re-splits (sub-pixel rounding must not loop)
        if (sizes.some((h, i) => Math.abs(h - (heights[i] ?? 0)) > 4)) setHeights(sizes);
      });
    });
    cells.forEach((cell) => observer.observe(cell));
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [wide, heights, items.length]);

  if (items.length === 0) return null;
  if (!wide) {
    return (
      <div className={cn("flex flex-col", gap, className)}>{items}</div>
    );
  }

  // first pass: alternate, then measure and split by real heights
  const gapPx = Number(/gap-(\d+(?:\.\d+)?)/.exec(gap)?.[1] ?? 4) * 4;
  const side = heights ? plan(heights, gapPx) : items.map((_, i) => i % 2);
  const full = items.map((item, i) => (side[i] === 2 ? { item, i } : null)).filter((x) => x !== null);
  // the shorter column's last card grows to the row's bottom line, so the two columns end
  // together and no hole is left under it (the split keeps that stretch small)
  const stretch = new Map<number, number>();
  if (heights) {
    const totals = [0, 1].map((c) => {
      const own = heights.filter((_, i) => side[i] === c);
      return own.reduce((a, b) => a + b, 0) + Math.max(0, own.length - 1) * gapPx;
    });
    if (totals[0] > 0 && totals[1] > 0 && Math.abs(totals[0] - totals[1]) > 1) {
      const short = totals[0] < totals[1] ? 0 : 1;
      const last = side.lastIndexOf(short);
      if (last >= 0) stretch.set(last, heights[last] + Math.abs(totals[0] - totals[1]));
    }
  }
  return (
    <div ref={box} className={cn("grid grid-cols-2", gap, className)}>
      {[0, 1].map((c) =>
        items.some((_, i) => side[i] === c) ? (
          <div key={c} className={cn("flex min-w-0 flex-col", gap)}>
            {items.map((item, i) =>
              side[i] === c ? (
                <div
                  key={item.key ?? i}
                  data-cell={i}
                  data-stretch={stretch.has(i) ? Math.round(stretch.get(i)!) : undefined}
                  className={cn("min-w-0", stretch.has(i) && "flex flex-1 flex-col [&>*]:flex-1")}
                >
                  {item}
                </div>
              ) : null,
            )}
          </div>
        ) : null,
      )}
      {full.map(({ item, i }) => (
        <div key={item.key ?? i} data-cell={i} data-full="1" className="col-span-2 min-w-0">
          {item}
        </div>
      ))}
    </div>
  );
}
