"use client";

import { Plus } from "lucide-react";
import { useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { FilterSelect, SearchBox } from "@/components/ui/filters";
import { PageHeader } from "@/components/ui/page-header";
import { Stat } from "@/components/ui/stat";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, request, type Paged } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Source = {
  id: string;
  kb: "A" | "B" | "C";
  title: string | null;
  url: string | null;
  publisher: string | null;
  category: string | null;
  restricted: boolean;
  licence_note: string | null;
  created_at: string;
  chunks: number;
};

const KB_NAMES: Record<string, string> = { A: "General knowledge", B: "Market and research", C: "Project uploads" };

export default function KnowledgePage() {
  const [kb, setKb] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const [promote, setPromote] = useState<Source | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stats = useApi<{ sources: Record<string, number>; chunks: Record<string, number> }>("/kb/stats");
  const rows = useApi<Paged<Source>>(`/kb/sources${qs({ kb, q, page, page_size: 25 })}`);

  async function act(source: Source, what: "reembed" | "restrict") {
    setError(null);
    setNotice(null);
    try {
      if (what === "reembed") {
        const r = await request<{ chunks: number; model: string }>(`/kb/sources/${source.id}/reembed`, { method: "POST" });
        setNotice(`Re-embedded ${r.chunks} chunks with ${r.model}.`);
      } else {
        await request(`/kb/sources/${source.id}`, { method: "PATCH", body: { restricted: !source.restricted } });
        await rows.reload();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    }
  }

  return (
    <RequirePermission perm="kb.manage">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Platform"
          title="Knowledge base"
          description="Documents the analysis retrieves from. Project uploads stay private unless promoted with a licence."
          actions={<Button size="sm" onClick={() => setAdding(true)}><Plus className="size-4" /> Add document</Button>}
        />
        <div className="grid gap-4 sm:grid-cols-3">
          {(["A", "B", "C"] as const).map((k) => (
            <Stat key={k} label={KB_NAMES[k]} value={stats.data ? fmtNumber(stats.data.sources[k] ?? 0) : "—"}
              hint={stats.data ? `${fmtNumber(stats.data.chunks[k] ?? 0)} chunks` : undefined} />
          ))}
        </div>
        {notice && <p role="status" className="rounded-lg bg-success-soft px-3 py-2 text-[13px] font-medium text-success">{notice}</p>}
        <InlineError message={error} />
        <div className="if-card flex flex-col">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <SearchBox value={q} onChange={(v) => { setQ(v); setPage(1); }} placeholder="Search titles" className="min-w-[220px] flex-1" />
            <FilterSelect label="Base" value={kb} onChange={(v) => { setKb(v); setPage(1); }}
              options={[{ value: "", label: "All" }, { value: "A", label: KB_NAMES.A }, { value: "B", label: KB_NAMES.B }, { value: "C", label: KB_NAMES.C }]} />
          </div>
          {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.items.length === 0 ? (
            <EmptyState title="No documents" />
          ) : (
            <>
              <Table>
                <thead>
                  <tr><Th>Title</Th><Th>Base</Th><Th>Publisher</Th><Th className="text-right">Chunks</Th><Th>Added</Th><Th /></tr>
                </thead>
                <tbody>
                  {rows.data.items.map((s) => (
                    <Tr key={s.id}>
                      <Td>
                        <p className="max-w-[380px] truncate font-medium" title={s.title ?? undefined}>{s.title ?? "Untitled"}</p>
                        {s.restricted && <Badge tone="warning">restricted</Badge>}
                      </Td>
                      <Td className="text-muted">{KB_NAMES[s.kb] ?? s.kb}</Td>
                      <Td className="text-muted">{s.publisher ?? "—"}</Td>
                      <Td className="text-right tabular">{fmtNumber(s.chunks)}</Td>
                      <Td className="whitespace-nowrap text-muted">{fmtDate(s.created_at)}</Td>
                      <Td className="whitespace-nowrap text-right">
                        {s.kb === "C" && !s.restricted && <Button size="sm" variant="secondary" onClick={() => setPromote(s)}>Promote</Button>}
                        <Button size="sm" variant="ghost" onClick={() => act(s, "restrict")}>{s.restricted ? "Unrestrict" : "Restrict"}</Button>
                        <Button size="sm" variant="ghost" onClick={() => act(s, "reembed")}>Re-embed</Button>
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination page={rows.data.page} pageSize={rows.data.page_size} total={rows.data.total} onPage={setPage} />
            </>
          )}
        </div>
        <AddDialog open={adding} onClose={() => setAdding(false)} onDone={() => { void rows.reload(); void stats.reload(); }} />
        <PromoteDialog source={promote} onClose={() => setPromote(null)} onDone={() => { void rows.reload(); void stats.reload(); }} />
      </div>
    </RequirePermission>
  );
}

function AddDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({ kb: "A", title: "", url: "", publisher: "", text: "", licence_note: "", attribution: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await request("/kb/sources", { method: "POST", body: { ...form, url: form.url || null, publisher: form.publisher || null } });
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Add a document" description="Text is chunked and embedded right away. Licence and attribution are required.">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Base" htmlFor="kb-kb"><Select id="kb-kb" value={form.kb} onChange={set("kb")}><option value="A">{KB_NAMES.A}</option><option value="B">{KB_NAMES.B}</option></Select></Field>
          <Field label="Publisher" htmlFor="kb-pub"><Input id="kb-pub" value={form.publisher} onChange={set("publisher")} /></Field>
        </div>
        <Field label="Title" htmlFor="kb-title"><Input id="kb-title" required minLength={2} value={form.title} onChange={set("title")} /></Field>
        <Field label="Source URL" htmlFor="kb-url"><Input id="kb-url" type="url" value={form.url} onChange={set("url")} /></Field>
        <Field label="Text" htmlFor="kb-text" hint="At least 50 characters"><Textarea id="kb-text" rows={6} required minLength={50} value={form.text} onChange={set("text")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Licence" htmlFor="kb-lic"><Input id="kb-lic" required value={form.licence_note} onChange={set("licence_note")} placeholder="CC BY 4.0" /></Field>
          <Field label="Attribution" htmlFor="kb-attr"><Input id="kb-attr" required value={form.attribution} onChange={set("attribution")} /></Field>
        </div>
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Adding…" : "Add document"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function PromoteDialog({ source, onClose, onDone }: { source: Source | null; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({ kb: "A", licence_note: "", attribution: "", reason: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!source) return;
    setBusy(true);
    setError(null);
    try {
      await request(`/kb/sources/${source.id}/promote`, { method: "POST", body: form });
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not promote.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open={source !== null} onClose={onClose} title="Promote to a public base"
      description="Copies this user's document so every analysis can use it. Only do this with the owner's permission and a clear licence.">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <p className="truncate text-[13px] font-medium text-ink">{source?.title}</p>
        <Field label="Into" htmlFor="pr-kb"><Select id="pr-kb" value={form.kb} onChange={set("kb")}><option value="A">{KB_NAMES.A}</option><option value="B">{KB_NAMES.B}</option></Select></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Licence" htmlFor="pr-lic"><Input id="pr-lic" required value={form.licence_note} onChange={set("licence_note")} /></Field>
          <Field label="Attribution" htmlFor="pr-attr"><Input id="pr-attr" required value={form.attribution} onChange={set("attribution")} /></Field>
        </div>
        <Field label="Reason" htmlFor="pr-reason" hint="Recorded in the audit log"><Textarea id="pr-reason" rows={2} required minLength={3} value={form.reason} onChange={set("reason")} /></Field>
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Promoting…" : "Promote"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
