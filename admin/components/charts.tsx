"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { fmtNumber } from "@/lib/format";

type Point = { day: string; value: number };

function shortDay(day: string) {
  const d = new Date(`${day}T00:00:00Z`);
  return new Intl.DateTimeFormat("en", { day: "numeric", month: "short", timeZone: "UTC" }).format(d);
}

/** One series per day: thin bars in the key chart token (Electric Cyan), rounded data ends, hover tooltip. */
export function DailyBars({ data, label, height = 200 }: { data: Point[]; label: string; height?: number }) {
  const total = data.reduce((sum, p) => sum + p.value, 0);
  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="sr-only">
        {label}: {fmtNumber(total)} over {data.length} days.
      </figcaption>
      <div style={{ height }} aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 6, right: 4, bottom: 0, left: -12 }} barCategoryGap={2}>
            <CartesianGrid vertical={false} stroke="var(--if-chart-grid)" strokeDasharray="0" />
            <XAxis
              dataKey="day"
              tickFormatter={shortDay}
              tick={{ fill: "var(--if-muted)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              minTickGap={24}
            />
            <YAxis
              allowDecimals={false}
              tick={{ fill: "var(--if-muted)", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              width={48}
              tickFormatter={(v: number) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(v))}
            />
            <Tooltip
              cursor={{ fill: "var(--if-surface-soft)" }}
              contentStyle={{
                background: "var(--if-surface)",
                border: "1px solid var(--if-line)",
                boxShadow: "var(--if-shadow-2)",
                borderRadius: 8,
                fontSize: 12,
                color: "var(--if-ink)",
              }}
              labelFormatter={(d) => shortDay(String(d))}
              formatter={(v) => [fmtNumber(Number(v)), label]}
            />
            <Bar dataKey="value" fill="var(--if-chart-1)" radius={[4, 4, 0, 0]} maxBarSize={18} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
