import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export type Tone = "neutral" | "primary" | "success" | "warning" | "danger" | "accent" | "info";

const tones: Record<Tone, string> = {
  neutral: "bg-surface-soft text-muted",
  primary: "bg-primary-soft text-primary",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  accent: "bg-accent-soft text-accent",
  info: "bg-info-soft text-info",
};

export function Badge({ tone = "neutral", className, ...props }: ComponentProps<"span"> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-[3px] text-[12px] font-medium whitespace-nowrap",
        tones[tone],
        className,
      )}
      {...props}
    />
  );
}

const STATUS_TONE: Record<string, Tone> = {
  active: "success", suspended: "danger", pending_deletion: "warning", deleted: "neutral", invited: "info",
  disabled: "neutral", open: "primary", pending: "warning", on_hold: "neutral", resolved: "success", closed: "neutral",
  queued: "neutral", running: "accent", retrying: "accent", succeeded: "success", failed: "danger", cancelled: "neutral",
  urgent: "danger", high: "warning", normal: "neutral", low: "neutral", draft: "neutral", analysing: "accent",
  ready: "success", archived: "neutral", completed: "success", processing: "accent", canceled: "neutral",
  info: "info", warning: "warning", critical: "danger",
};

/** Status with its words, never colour alone. */
export function StatusBadge({ value, className }: { value: string; className?: string }) {
  return (
    <Badge tone={STATUS_TONE[value] ?? "neutral"} className={className}>
      <span className={cn("size-1.5 rounded-full bg-current", value === "running" && "animate-pulse")} />
      {value.replace(/_/g, " ")}
    </Badge>
  );
}
