import { Lock } from "lucide-react";
import type { ReactNode } from "react";

import { AuthArt } from "@/components/auth/AuthArt";
import { AuthCards } from "@/components/auth/AuthCards";
import { Logo } from "@/components/brand/Logo";
import { cn } from "@/lib/utils";

const PUNCH_LINE = ["Keep watch.", "Keep every idea moving."] as const;

function Brand({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center gap-3", className)}>
      <Logo href="/login" size="size-10" className="text-inherit" />
      <span className="rounded-md bg-terracotta px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
        Admin
      </span>
    </div>
  );
}

/**
 * Frame for sign-in, second factor and invitation pages: the brand panel on the left, the form on
 * the right. Below 1024px only the form shows, with the logo above it.
 */
export function AuthFrame({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <main className="grid min-h-screen bg-canvas lg:grid-cols-[1.05fr_1fr]">
      <div className="hidden lg:block">
        <section
          aria-label="About the admin portal"
          className="if-dark-scope sticky top-0 flex h-screen flex-col overflow-hidden bg-brand-navy p-8"
        >
          <AuthArt />
          <Brand className="relative z-10 text-white" />
          <div className="flex flex-1 items-center py-6">
            <AuthCards />
          </div>
          <p className="if-word-rise relative z-10 mx-auto mb-2 text-center text-[clamp(1.4rem,2vw,1.9rem)] font-bold leading-[1.15] tracking-[-0.03em]">
            {PUNCH_LINE.map((line, l) => (
              <span key={line} className={cn("block", l === 0 ? "text-white" : "text-brand-copper")}>
                {line.split(" ").map((word, i) => (
                  <span key={i} style={{ "--i": i + l * 2 } as React.CSSProperties}>
                    {word}&nbsp;
                  </span>
                ))}
              </span>
            ))}
          </p>
        </section>
      </div>

      <section className="flex flex-col justify-center px-5 py-10 sm:px-12">
        <div className="mx-auto flex w-full max-w-[400px] animate-rise flex-col">
          <Brand className="mb-8 text-ink lg:hidden" />
          <div className="mb-7 flex flex-col gap-2">
            <h1 className="text-[clamp(1.75rem,2.6vw,2.25rem)] font-semibold leading-[1.1] tracking-[-0.03em] text-heading">
              {title}
            </h1>
            {subtitle && <p className="t-body text-muted">{subtitle}</p>}
          </div>
          <div className="flex flex-col gap-5">{children}</div>
          <p className="mt-6 flex items-center justify-center gap-1.5 text-[12px] text-muted">
            <Lock className="size-3.5" aria-hidden="true" /> Restricted area. Every action is recorded.
          </p>
        </div>
      </section>
    </main>
  );
}
