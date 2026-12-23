import type { ReactNode } from "react";

import { Logo } from "@/components/brand/Logo";

/** Standalone frame for sign-in, second factor and invitation pages. */
export function AuthFrame({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <div className="if-mesh grid min-h-screen place-items-center px-4 py-10">
      <div className="w-full max-w-[420px]">
        <div className="mb-6 flex items-center gap-3">
          <Logo href="/login" size="size-10" />
          <span className="rounded-md bg-terracotta px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
            Admin
          </span>
        </div>
        <div className="if-card flex flex-col gap-5 p-6">
          <div className="flex flex-col gap-1">
            <h1 className="t-section text-ink">{title}</h1>
            {subtitle && <p className="text-[13.5px] leading-relaxed text-muted">{subtitle}</p>}
          </div>
          {children}
        </div>
        <p className="mt-4 text-center text-[12px] text-muted">Restricted area. Every action is recorded.</p>
      </div>
    </div>
  );
}
