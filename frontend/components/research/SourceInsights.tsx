"use client";

import { ArrowUpRight, Lightbulb, ListChecks, Quote, SearchX } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { BalancedColumns } from "@/components/ui/balanced-columns";
import { Card } from "@/components/ui/card";
import { SectionTitle } from "@/components/ui/page-header";
import type { Enrichment, EnrichmentReference } from "@/lib/types";

function Refs({ ids, refs }: { ids: string[]; refs: Map<string, EnrichmentReference> }) {
  return (
    <span className="inline-flex flex-wrap gap-1 align-middle">
      {ids.map((id) => {
        const ref = refs.get(id);
        return (
          <a
            key={id}
            href={`#insight-ref-${id}`}
            title={ref ? `${ref.title ?? "Source"}: “${ref.quote}”` : id}
            className="rounded-md bg-surface-soft px-1.5 py-0.5 font-mono text-[10.5px] text-muted transition-colors hover:text-primary"
          >
            {id}
          </a>
        );
      })}
    </span>
  );
}

/**
 * What the sources say about this project (``nlp.enrichment``): the idea widened into several
 * search angles, the hits reranked, and only points that quote a source word for word.
 */
export function SourceInsights({ data, guided }: { data: Enrichment; guided: boolean }) {
  const refs = new Map(data.verified_references.map((r) => [r.ref_id, r]));
  const cards = [];
  if (data.extracted_insights.length > 0) {
    cards.push(
      <Card key="insights" className="flex flex-col gap-3">
        <h3 className="t-sub flex items-center gap-2 text-ink">
          <Lightbulb className="size-4 text-primary" /> What the sources show
        </h3>
        <ul className="flex flex-col gap-2.5">
          {data.extracted_insights.map((item) => (
            <li key={item.insight} className="flex flex-col gap-1 text-[13px] leading-relaxed text-ink">
              <span>
                {item.insight} <Refs ids={item.ref_ids} refs={refs} />
              </span>
              {(item.requirement || item.cross_domain) && (
                <span className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted">
                  {item.cross_domain && <Badge tone="info">from a related industry</Badge>}
                  {item.requirement && <span>Serves: {item.requirement}</span>}
                </span>
              )}
            </li>
          ))}
        </ul>
      </Card>,
    );
  }
  if (data.project_improvements.length > 0) {
    cards.push(
      <Card key="improvements" className="flex flex-col gap-3">
        <h3 className="t-sub flex items-center gap-2 text-ink">
          <ListChecks className="size-4 text-primary" /> Changes the sources support
        </h3>
        <ul className="flex flex-col gap-3">
          {data.project_improvements.map((item) => (
            <li key={item.title + item.change} className="flex flex-col gap-1">
              <span className="text-[13px] font-medium text-ink">
                {item.title || item.change} <Refs ids={item.ref_ids} refs={refs} />
              </span>
              {item.title && <span className="text-[12.5px] leading-relaxed text-muted">{item.change}</span>}
              {item.requirements.length > 0 && (
                <ul className="list-disc pl-4 text-[12px] leading-relaxed text-muted">
                  {item.requirements.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      </Card>,
    );
  }
  // a founder never gets a list of gaps to fill: IdeaForm closes them itself
  if (!guided && data.missing_data.length > 0) {
    cards.push(
      <Card key="missing" className="flex flex-col gap-3">
        <h3 className="t-sub flex items-center gap-2 text-ink">
          <SearchX className="size-4 text-muted" /> Not in the sources yet
        </h3>
        <ul className="list-disc pl-4 text-[12.5px] leading-relaxed text-muted">
          {data.missing_data.map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
      </Card>,
    );
  }

  return (
    <section aria-label="Source insights" className="flex flex-col gap-4">
      <SectionTitle
        title="Source insights"
        description={`Searched from ${data.sub_queries.length + (data.hyde_passage ? 1 : 0)} angles, ${data.retrieval.candidates ?? 0} passages reranked, ${data.verified_references.length} quoted word for word. Every point links to its quote.`}
      />
      {cards.length > 1 ? <BalancedColumns>{cards}</BalancedColumns> : cards}
      {data.verified_references.length > 0 && (
        <details className="if-card p-5 text-[12.5px]">
          <summary className="cursor-pointer font-medium text-ink">
            Quotes behind these points ({data.verified_references.length})
          </summary>
          <ol className="mt-3 flex flex-col gap-3">
            {data.verified_references.map((ref) => (
              <li key={ref.ref_id} id={`insight-ref-${ref.ref_id}`} className="flex gap-2.5 scroll-mt-28">
                <span className="mt-0.5 font-mono text-[11px] text-muted">{ref.ref_id}</span>
                <div className="flex min-w-0 flex-col gap-1">
                  <p className="flex gap-1.5 text-[12.5px] leading-relaxed text-ink">
                    <Quote className="mt-0.5 size-3.5 shrink-0 text-muted" />
                    <span>{ref.quote}</span>
                  </p>
                  <span className="flex flex-wrap items-center gap-x-2 text-[11.5px] text-muted">
                    {ref.url ? (
                      <a href={ref.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-primary">
                        {ref.title ?? ref.url} <ArrowUpRight className="size-3" />
                      </a>
                    ) : (
                      <span>{ref.title ?? "Uploaded document"}</span>
                    )}
                    <span>· {ref.section ?? `chunk ${ref.chunk_index + 1}`}</span>
                    <span>· KB-{ref.kb}</span>
                  </span>
                </div>
              </li>
            ))}
          </ol>
        </details>
      )}
    </section>
  );
}
