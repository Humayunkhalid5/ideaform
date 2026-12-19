"use client";

import { AlertTriangle, Info, Megaphone, Wrench, X } from "lucide-react";
import { useEffect, useState } from "react";

import { BrandMark } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { saas, type Announcement } from "@/lib/saas";
import { cn } from "@/lib/utils";

/** Full-page notice shown instead of the workspace: a suspended account or maintenance mode. */
export function AccountNotice({
  kind,
  message,
  onRetry,
  onSignOut,
}: {
  kind: "suspended" | "maintenance";
  message: string;
  onRetry: () => void;
  onSignOut: () => void;
}) {
  const suspended = kind === "suspended";
  return (
    <div className="grid min-h-screen place-items-center bg-canvas px-5">
      <div className="flex max-w-md flex-col items-center gap-4 text-center">
        <BrandMark className="size-10 text-ink" animated={false} />
        <span className={cn("grid size-11 place-items-center rounded-full", suspended ? "bg-danger-soft text-danger" : "bg-warning-soft text-warning")}>
          {suspended ? <AlertTriangle className="size-5" /> : <Wrench className="size-5" />}
        </span>
        <div className="flex flex-col gap-1.5">
          <h1 className="t-sub text-ink">{suspended ? "Your account is suspended" : "IdeaForm is being updated"}</h1>
          <p className="text-[13.5px] leading-relaxed text-muted">
            {suspended
              ? "You cannot use your workspace right now. If you think this is a mistake, write to support from the email address of your account."
              : message}
          </p>
        </div>
        <div className="flex gap-2">
          {!suspended && <Button size="sm" onClick={onRetry}>Try again</Button>}
          <Button size="sm" variant={suspended ? "primary" : "ghost"} onClick={onSignOut}>Sign out</Button>
        </div>
      </div>
    </div>
  );
}

const DISMISSED_KEY = "ideaform_dismissed_announcements";

function dismissed(): string[] {
  try {
    return JSON.parse(window.localStorage.getItem(DISMISSED_KEY) ?? "[]") as string[];
  } catch {
    return [];
  }
}

const LEVEL = {
  info: { icon: Info, className: "bg-info-soft text-info" },
  warning: { icon: Megaphone, className: "bg-warning-soft text-warning" },
  critical: { icon: AlertTriangle, className: "bg-danger-soft text-danger" },
} as const;

/** Active announcements from the admin portal, one bar each; info and warning can be dismissed. */
export function AnnouncementBar() {
  const [items, setItems] = useState<Announcement[]>([]);

  useEffect(() => {
    let cancelled = false;
    saas
      .announcements()
      .then((list) => {
        if (cancelled) return;
        const hidden = dismissed();
        setItems(list.filter((a) => a.level === "critical" || !hidden.includes(a.id)));
      })
      .catch(() => undefined); // a missing banner never blocks the workspace
    return () => {
      cancelled = true;
    };
  }, []);

  if (items.length === 0) return null;

  function dismiss(id: string) {
    window.localStorage.setItem(DISMISSED_KEY, JSON.stringify([...dismissed(), id].slice(-50)));
    setItems((list) => list.filter((a) => a.id !== id));
  }

  return (
    <div className="flex flex-col">
      {items.map((a) => {
        const level = LEVEL[a.level] ?? LEVEL.info;
        return (
          <div key={a.id} role={a.level === "critical" ? "alert" : "status"} className={cn("flex items-start gap-2.5 px-4 py-2.5 text-[13px] sm:px-6", level.className)}>
            <level.icon className="mt-0.5 size-4 shrink-0" />
            <p className="min-w-0 flex-1">
              <span className="font-semibold">{a.title}</span>
              {a.body && <span className="text-ink/80"> {a.body}</span>}
            </p>
            {a.level !== "critical" && (
              <button type="button" onClick={() => dismiss(a.id)} aria-label="Dismiss announcement" className="grid size-6 shrink-0 place-items-center rounded-md hover:bg-surface/60">
                <X className="size-3.5" />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
