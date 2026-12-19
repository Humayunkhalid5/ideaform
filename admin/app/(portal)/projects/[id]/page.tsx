"use client";

import { ArrowLeft, Lock } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";

import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { ActionDialog } from "@/components/ui/action-dialog";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, request } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";
import type { Run } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type ProjectDetail = {
  id: string;
  title: string;
  category: string;
  help_level: string | null;
  status: string;
  expertise: string | null;
  location: string | null;
  created_at: string;
  updated_at: string;
  user: { id: string; email: string } | null;
  versions: number;
  sources: number;
  runs: Run[];
};

type Content = {
  version: { version_no: number; idea_text: string; structured_idea: Record<string, unknown> | null; created_at: string } | null;
  requirements: { req_type: string; description: string; priority: string | null; source: string | null; confirmed: boolean }[];
  evaluation: { overall_score: number | null; summary: string | null; risks: unknown; created_at: string } | null;
  artifacts: string[];
};

export default function ProjectDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { can } = useAdminSafe();
  const project = useApi<ProjectDetail>(`/projects/${id}`);
  const [action, setAction] = useState<null | "content" | "archive" | "delete">(null);
  const [content, setContent] = useState<Content | null>(null);

  if (project.error) return <div className="if-card"><ErrorState message={project.error} onRetry={project.reload} /></div>;
  const p = project.data;

  return (
    <RequirePermission perm="projects.read">
      <div className="flex flex-col gap-5">
        <Link href="/projects" className="flex w-fit items-center gap-1.5 text-[12.5px] text-muted hover:text-ink">
          <ArrowLeft className="size-3.5" /> Projects
        </Link>
        {!p ? (
          <div className="if-card"><TableSkeleton rows={3} cols={3} /></div>
        ) : (
          <>
            <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
              <div className="flex min-w-0 flex-col gap-1">
                <p className="t-label text-primary">Project</p>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="t-section text-ink">{p.title}</h1>
                  <StatusBadge value={p.status} />
                </div>
                <p className="text-[13px] text-muted">
                  {p.category}
                  {p.user && <> · owned by <Link href={`/users/${p.user.id}`} className="text-ink hover:underline">{p.user.email}</Link></>}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {can("projects.read_content") && !content && (
                  <Button size="sm" variant="secondary" onClick={() => setAction("content")}><Lock className="size-4" /> View content</Button>
                )}
                {can("users.write") && p.status !== "archived" && <Button size="sm" variant="secondary" onClick={() => setAction("archive")}>Archive</Button>}
                {can("users.delete") && <Button size="sm" variant="danger" onClick={() => setAction("delete")}>Delete project</Button>}
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-4">
              {[
                ["Versions", fmtNumber(p.versions)],
                ["Research sources", fmtNumber(p.sources)],
                ["Created", fmtDateTime(p.created_at)],
                ["Updated", fmtDateTime(p.updated_at)],
              ].map(([label, value]) => (
                <div key={label} className="if-card p-4">
                  <p className="t-label text-muted">{label}</p>
                  <p className="mt-1 text-[15px] font-semibold text-ink tabular">{value}</p>
                </div>
              ))}
            </div>

            {content && <ContentView content={content} />}

            <section className="if-card">
              <h2 className="t-title border-b border-line p-4 text-ink">Recent analyses</h2>
              {p.runs.length === 0 ? (
                <p className="p-4 text-[13px] text-muted">No runs yet.</p>
              ) : (
                <Table>
                  <thead><tr><Th>Agent</Th><Th>Status</Th><Th className="text-right">Tokens</Th><Th>Started</Th><Th>Error</Th></tr></thead>
                  <tbody>
                    {p.runs.map((r) => (
                      <Tr key={r.id}>
                        <Td className="font-mono text-[12px]">{r.agent_name}</Td>
                        <Td><StatusBadge value={r.status} /></Td>
                        <Td className="text-right tabular">{fmtNumber(r.tokens)}</Td>
                        <Td className="text-muted">{fmtDateTime(r.started_at)}</Td>
                        <Td className="max-w-[320px] truncate text-danger">{r.error_message ?? ""}</Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </section>
          </>
        )}

        <ActionDialog open={action === "content"} onClose={() => setAction(null)} title="View the idea's content"
          description="You are about to read a customer's private idea. Say why; it is recorded with your name."
          confirmLabel="View content" reasonLabel="Reason (for example the ticket number)"
          onConfirm={async (reason) => setContent(await request<Content>(`/projects/${id}/content${qs({ reason })}`))} />
        <ActionDialog open={action === "archive"} onClose={() => setAction(null)} title="Archive this project" confirmLabel="Archive"
          description="The owner still sees it, marked archived." reasonLabel="Reason"
          onConfirm={async (reason) => { await request(`/projects/${id}/archive`, { method: "POST", body: { reason } }); await project.reload(); }} />
        <ActionDialog open={action === "delete"} onClose={() => setAction(null)} title="Delete this project" danger confirmLabel="Delete permanently"
          description="The project, its versions, research and documents are removed for good." reasonLabel="Reason"
          onConfirm={async (reason) => { await request(`/projects/${id}`, { method: "DELETE", body: { reason } }); router.push("/projects"); }} />
      </div>
    </RequirePermission>
  );
}

function ContentView({ content }: { content: Content }) {
  return (
    <section className="if-card flex flex-col gap-4 p-5">
      <div className="flex items-center gap-2">
        <h2 className="t-title text-ink">Idea content</h2>
        <span className="text-[12px] text-muted">This view was recorded in the audit log.</span>
      </div>
      {content.version ? (
        <div className="flex flex-col gap-1">
          <p className="t-label text-muted">Version {content.version.version_no}</p>
          <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-ink">{content.version.idea_text}</p>
        </div>
      ) : (
        <p className="text-[13px] text-muted">No version saved yet.</p>
      )}
      {content.requirements.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="t-label text-muted">Requirements</p>
          <ul className="flex flex-col gap-1.5 text-[13px] text-ink">
            {content.requirements.map((r, i) => (
              <li key={i} className="flex gap-2">
                <span className="shrink-0 font-mono text-[11.5px] text-muted">{r.req_type}</span>
                <span>{r.description}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {content.evaluation && (
        <div className="flex flex-col gap-1">
          <p className="t-label text-muted">Latest evaluation · score {content.evaluation.overall_score ?? "—"}</p>
          {content.evaluation.summary && <p className="whitespace-pre-wrap text-[13px] text-ink">{content.evaluation.summary}</p>}
        </div>
      )}
      {content.artifacts.length > 0 && (
        <p className="text-[12.5px] text-muted">Documents: {content.artifacts.join(", ")}</p>
      )}
    </section>
  );
}
