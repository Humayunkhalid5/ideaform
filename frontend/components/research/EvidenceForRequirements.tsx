"use client";

import { ArrowUpRight, BookOpenCheck, Loader2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { useWhenAnalysisFinishes } from "@/components/project/ProjectContext";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { Insights } from "@/lib/types";

const ORIGIN: Record<string, string> = {
  A: "Shared business knowledge",
  B: "Shared technical knowledge",
  C: "Your project's research",
};

function origin(kb: string, sourceType: string | null): string {
  if (kb === "C" && sourceType === "upload") return "Your upload";
  return ORIGIN[kb] ?? "Knowledge";
}

/**
 * What the whole knowledge (shared datasets and guides plus this project's own sources) says
 * about each requirement. Only excerpts that are about THIS project are shown, cut down to the
 * sentences that serve the requirement, each with its source. Read-only: the same for both users.
 */
export function EvidenceForRequirements({ projectId }: { projectId: string }) {
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState(false);

  const load = useCallback(() => {
    api
      .insights(projectId)
      .then((d) => {
        setData(d);
        setError(false);
      })
      .catch(() => setError(true));
  }, [projectId]);

  useEffect(() => {
    load();
  }, [load]);
  useWhenAnalysisFinishes(load);

  if (error) return null;
  if (!data) {
    return (
      <Card className="flex items-center gap-2 text-[13px] text-muted">
        <Loader2 className="size-4 animate-spin" /> Reading the knowledge for your requirements…
      </Card>
    );
  }

  const total = Object.values(data.knowledge_size).reduce((a, b) => a + b, 0);
  const shown = data.groups.reduce((n, g) => n + g.items.length, 0);

  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <p className="t-label flex items-center gap-1.5 text-accent">
          <BookOpenCheck className="size-3.5" /> Evidence for your requirements
        </p>
        <h3 className="t-title text-ink">What the knowledge says about this project</h3>
        <p className="max-w-3xl text-[12.5px] leading-relaxed text-muted">
          Searched {total.toLocaleString()} passages from the shared knowledge bases and this
          project&apos;s sources. Only excerpts that are about this project are shown ({shown}),
          each next to the requirement it supports.
        </p>
      </div>

      {data.groups.length === 0 ? (
        <p className="rounded-lg bg-surface-soft px-3 py-2.5 text-[12.5px] leading-relaxed text-muted">
          Nothing in the knowledge is about this project yet. Research adds sources as the analysis
          runs, and documents you upload here are used too.
        </p>
      ) : (
        <ul className="grid gap-3 lg:grid-cols-2">
          {data.groups.map((group) => (
            <li key={group.need} className="flex flex-col gap-2 rounded-xl border border-line bg-surface p-3.5">
              <p className="text-[12.5px] font-medium leading-snug text-ink">{group.need}</p>
              <ul className="flex flex-col gap-2">
                {group.items.map((item, i) => (
                  <li key={i} className="rounded-lg border-l-2 border-accent bg-surface-soft px-3 py-2">
                    <p className="text-[12.5px] leading-relaxed text-ink/90">“{item.text}”</p>
                    <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
                      <Badge tone={item.kb === "C" ? "accent" : "neutral"}>{origin(item.kb, item.source_type)}</Badge>
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-0.5 text-primary hover:underline"
                        >
                          {item.title || "source"} <ArrowUpRight className="size-3" />
                        </a>
                      ) : (
                        <span>{item.title}</span>
                      )}
                    </p>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
