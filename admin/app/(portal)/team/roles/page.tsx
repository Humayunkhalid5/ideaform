"use client";

import { Plus } from "lucide-react";
import { useMemo, useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { request } from "@/lib/api";
import type { PermissionDef, Role } from "@/lib/types";
import { useApi } from "@/lib/use-api";

export default function RolesPage() {
  const roles = useApi<Role[]>("/roles");
  const perms = useApi<PermissionDef[]>("/permissions");
  const [editing, setEditing] = useState<Role | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(role: Role) {
    setError(null);
    try {
      await request(`/roles/${role.id}`, { method: "DELETE" });
      await roles.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete.");
    }
  }

  return (
    <RequirePermission perm="roles.manage">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Access"
          title="Roles"
          description="A role is a set of permissions. You can only grant permissions you hold yourself. Super Admin cannot be changed."
          actions={<Button size="sm" onClick={() => setEditing("new")}><Plus className="size-4" /> New role</Button>}
        />
        <InlineError message={error} />
        {roles.error ? <div className="if-card"><ErrorState message={roles.error} onRetry={roles.reload} /></div> : !roles.data ? (
          <div className="if-card"><TableSkeleton /></div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {roles.data.map((r) => (
              <section key={r.id} className="if-card flex flex-col gap-3 p-5">
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <h2 className="t-title text-ink">{r.name}</h2>
                    <p className="text-[12.5px] text-muted">{r.description ?? r.key}</p>
                  </div>
                  {r.is_system && <Badge>built-in</Badge>}
                  <Badge tone="primary">{r.members} {r.members === 1 ? "member" : "members"}</Badge>
                </div>
                <div className="flex flex-wrap gap-1">
                  {r.permissions.map((p) => <code key={p} className="rounded bg-surface-soft px-1.5 py-0.5 font-mono text-[11px] text-muted">{p}</code>)}
                </div>
                {r.editable && (
                  <div className="flex gap-2">
                    <Button size="sm" variant="secondary" onClick={() => setEditing(r)}>Edit permissions</Button>
                    {!r.is_system && r.members === 0 && <Button size="sm" variant="ghost" onClick={() => remove(r)}>Delete</Button>}
                  </div>
                )}
              </section>
            ))}
          </div>
        )}
        {editing !== null && perms.data && (
          <RoleForm key={editing === "new" ? "new" : editing.id} role={editing} perms={perms.data} onClose={() => setEditing(null)} onSaved={roles.reload} />
        )}
      </div>
    </RequirePermission>
  );
}

function RoleForm({ role, perms, onClose, onSaved }: { role: Role | "new"; perms: PermissionDef[]; onClose: () => void; onSaved: () => void }) {
  const base = role === "new" ? null : role;
  const [key, setKey] = useState("");
  const [name, setName] = useState(base?.name ?? "");
  const [description, setDescription] = useState(base?.description ?? "");
  const [selected, setSelected] = useState<string[]>(base?.permissions ?? []);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const areas = useMemo(() => {
    const m = new Map<string, PermissionDef[]>();
    for (const p of perms) m.set(p.area, [...(m.get(p.area) ?? []), p]);
    return [...m.entries()];
  }, [perms]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (base) await request(`/roles/${base.id}`, { method: "PATCH", body: { name, description: description || null, permissions: selected } });
      else await request("/roles", { method: "POST", body: { key, name, description: description || null, permissions: selected } });
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title={base ? `Edit ${base.name}` : "New role"} className="max-w-[640px]">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Name" htmlFor="r-name"><Input id="r-name" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          {!base && (
            <Field label="Key" htmlFor="r-key" hint="Lowercase, e.g. qa_reviewer">
              <Input id="r-key" required pattern="[a-z][a-z0-9_]{2,40}" value={key} onChange={(e) => setKey(e.target.value)} />
            </Field>
          )}
        </div>
        <Field label="Description" htmlFor="r-desc"><Input id="r-desc" value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <div className="flex max-h-[45vh] flex-col gap-3 overflow-y-auto pr-1">
          {areas.map(([area, items]) => (
            <fieldset key={area} className="flex flex-col gap-1.5">
              <legend className="t-label mb-1 text-muted">{area}</legend>
              {items.map((p) => (
                <label key={p.key} className="flex items-start gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={selected.includes(p.key)}
                    onChange={(e) => setSelected(e.target.checked ? [...selected, p.key] : selected.filter((x) => x !== p.key))}
                  />
                  <span><code className="font-mono text-[12px] text-ink">{p.key}</code>{p.description && <span className="block text-[12px] text-muted">{p.description}</span>}</span>
                </label>
              ))}
            </fieldset>
          ))}
        </div>
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save role"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
