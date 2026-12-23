import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * The one header every project tab opens with: eyebrow, title, an optional mono meta line,
 * a short description and the tab's own controls on the right. Keeps the title in the same
 * place on every tab, so moving between tabs does not shift the page.
 */
export function PageHeader({
  eyebrow,
  title,
  meta,
  description,
  actions,
  className,
}: {
  eyebrow: string;
  title: ReactNode;
  meta?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col justify-between gap-4 lg:flex-row lg:items-end", className)}>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="t-label text-primary">{eyebrow}</p>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 className="t-section text-heading">{title}</h2>
          {meta && <span className="font-mono text-[12px] tabular text-muted">{meta}</span>}
        </div>
        {description && <p className="t-body max-w-2xl text-muted">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** A heading for a section inside a tab (one level below PageHeader). */
export function SectionTitle({
  icon,
  title,
  description,
  actions,
  className,
}: {
  icon?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col justify-between gap-2 md:flex-row md:items-end", className)}>
      <div className="flex min-w-0 flex-col gap-0.5">
        <h3 className="t-title flex items-center gap-2 text-heading">
          {icon}
          {title}
        </h3>
        {description && <p className="max-w-3xl text-[12.5px] leading-relaxed text-muted">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
