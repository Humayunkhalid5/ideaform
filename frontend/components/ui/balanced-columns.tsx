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

  if (items.length === 0) return null;
  if (!wide) {
    return (
      <div className={cn("flex flex-col", gap, className)}>{items}</div>
    );
  }

  // first pass: alternate, then measure and split by real heights
  const side = heights ? split(heights) : items.map((_, i) => i % 2);
  return (
    <div ref={box} className={cn("grid grid-cols-2 items-start", gap, className)}>
      {[0, 1].map((c) => (
        <div key={c} className={cn("flex min-w-0 flex-col", gap)}>
          {items.map((item, i) =>
            side[i] === c ? (
              <div key={item.key ?? i} data-cell={i} className="min-w-0">
                {item}
              </div>
            ) : null,
          )}
        </div>
      ))}
    </div>
  );
}
