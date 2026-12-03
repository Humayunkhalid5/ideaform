"use client";

import { ArrowUpRight, BookOpenCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { useWhenAnalysisFinishes } from "@/components/project/ProjectContext";
import { Badge } from "@/components/ui/badge";
import { BalancedColumns } from "@/components/ui/balanced-columns";
import { SectionTitle } from "@/components/ui/page-header";
import { api } from "@/lib/api";
import type { Insights } from "@/lib/types";
import { cn, plainText } from "@/lib/utils";

const ORIGIN: Record<string, string> = {
  A: "Shared business knowledge",
  B: "Shared technical knowledge",
  C: "Your project's research",
};

function origin(kb: string, sourceType: string | null): string {
  if (kb === "C" && sourceType === "upload") return "Your upload";
  return ORIGIN[kb] ?? "Knowledge";
}

/** A long excerpt shows four lines first; the rest is one click away. */
function Quote({ text: raw }: { text: string }) {
  const [open, setOpen] = useState(false);
  const text = plainText(raw).replace(/^["“”']+|["“”']+$/g, "");
  const long = text.length > 260;
  return (
    <div className="border-l-2 border-accent pl-3">
      <p className={cn("text-[13px] leading-relaxed text-ink/90", long && !open && "line-clamp-4")}>“{text}”</p>
      {long && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="mt-1 text-[12px] font-medium text-primary hover:underline"
        >
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

type Group = Insights["groups"][number];

function GroupCard({ group }: { group: Group }) {
  return (
    <article className="if-card flex flex-col gap-3 p-5">
      <p className="t-sub leading-snug text-ink">{group.need}</p>
      <ul className="flex flex-col divide-y divide-line">
        {group.items.map((item, i) => (
          <li key={i} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
            <Quote text={item.text} />
            <p className="flex flex-wrap items-center gap-1.5 pl-3 text-[12px] text-muted">
              <Badge tone={item.kb === "C" ? "accent" : "neutral"}>{origin(item.kb, item.source_type)}</Badge>
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-w-0 items-center gap-0.5 text-primary hover:underline"
                >
                  <span className="truncate">{item.title || "source"}</span> <ArrowUpRight className="size-3 shrink-0" />
                </a>
              ) : (
                <span>{item.title}</span>
              )}
            </p>
          </li>
        ))}
      </ul>
    </article>
  );
}

/**
 * What the whole knowledge (shared datasets and guides plus this project's own sources) says
 * about each requirement. Only excerpts that are about THIS project are shown, cut down to the
 * sentences that serve the requirement, each with its source. Read-only: the same for both users.
 */
export function EvidenceForRequirements({ projectId, refreshKey }: { projectId: string; refreshKey?: string | null }) {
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

  // read once, again when the page says research has new results, and when the analysis ends:
  // the section shows complete, in its final layout, instead of reshuffling as steps land
  useEffect(() => {
    load();
  }, [load, refreshKey]);
  useWhenAnalysisFinishes(load, { steps: false });

  if (error) return null;
  // nothing is reserved while the knowledge is read: the section appears when it has excerpts
  if (!data || data.groups.length === 0) return null;

  const total = Object.values(data.knowledge_size).reduce((a, b) => a + b, 0);
  const shown = data.groups.reduce((n, g) => n + g.items.length, 0);

  return (
    <section aria-label="Evidence for your requirements" className="flex flex-col gap-3">
      <SectionTitle
        icon={<BookOpenCheck className="size-5 text-accent" />}
        title="What the knowledge says about this project"
        description={`Searched ${total.toLocaleString()} passages from the shared knowledge bases and this project's sources. Only excerpts about this project are shown (${shown}), each under the requirement it supports.`}
      />

      {/* two columns that end level (one column on narrow screens), in the order given */}
      <BalancedColumns>
        {data.groups.map((group) => (
          <GroupCard key={group.need} group={group} />
        ))}
      </BalancedColumns>
    </section>
  );
}
