import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function Stat({ label, value, hint, tone, href }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "danger" | "warning"; href?: string }) {
  const body = (
    <>
      <p className="t-label text-muted">{label}</p>
      <p className={cn("text-[26px] font-semibold tabular leading-tight text-ink", tone === "danger" && "text-danger", tone === "warning" && "text-warning")}>
        {value}
      </p>
      {hint && <p className="text-[12px] text-muted">{hint}</p>}
    </>
  );
  return href ? (
    <a href={href} className="if-card flex flex-col gap-1 p-4 transition-colors hover:bg-surface-soft">
      {body}
    </a>
  ) : (
    <div className="if-card flex flex-col gap-1 p-4">{body}</div>
  );
}
