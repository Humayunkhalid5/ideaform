"use client";

import { Copy, UserPlus } from "lucide-react";
import { useState } from "react";

import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { request, type Paged } from "@/lib/api";
import { useRequire2fa } from "@/lib/auth-config";
import { fmtDate, fmtRelative } from "@/lib/format";
import type { Admin, Role } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Invite = { id: string; email: string; expires_at: string; expired: boolean; created_at: string };

export default function TeamPage() {
  const { admin: me } = useAdminSafe();
  const admins = useApi<Paged<Admin>>("/admins?page_size=100");
  const invites = useApi<Invite[]>("/admins/invites");
  const roles = useApi<Role[]>("/roles");
  const [inviting, setInviting] = useState(false);
  const [editing, setEditing] = useState<Admin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const require2fa = useRequire2fa();

  async function act(path: string, method = "POST") {
    setError(null);
    try {
      await request(path, { method });
      await Promise.all([admins.reload(), invites.reload()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    }
  }

  return (
    <RequirePermission perm="admins.manage">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Access"
          title="Admins"
          description={
            require2fa === false
              ? "Everyone with access to this portal. New admins join by invitation and choose a password."
              : "Everyone with access to this portal. New admins join by invitation and must set up two-step sign-in."
          }
          actions={<Button size="sm" onClick={() => setInviting(true)}><UserPlus className="size-4" /> Invite admin</Button>}
        />
        <InlineError message={error} />
        <div className="if-card">
          {admins.error ? <ErrorState message={admins.error} onRetry={admins.reload} /> : !admins.data ? <TableSkeleton /> : (
            <Table>
              <thead><tr><Th>Admin</Th><Th>Roles</Th><Th>Status</Th><Th>Two-step</Th><Th>Last sign-in</Th><Th /></tr></thead>
              <tbody>
                {admins.data.items.map((a) => (
                  <Tr key={a.id}>
                    <Td>
                      <p className="font-medium">{a.full_name || a.email}{a.id === me.id && <span className="ml-1.5 text-[12px] text-muted">(you)</span>}</p>
                      <p className="text-[12px] text-muted">{a.email}</p>
                    </Td>
                    <Td><div className="flex flex-wrap gap-1">{a.roles.map((r) => <Badge key={r.id} tone="primary">{r.name}</Badge>)}</div></Td>
                    <Td><StatusBadge value={a.status} /></Td>
                    <Td>
                      {a.totp_enabled ? (
                        <Badge tone="success">on</Badge>
                      ) : require2fa === false ? (
                        <Badge>off</Badge>
                      ) : (
                        <Badge tone="warning">not set up</Badge>
                      )}
                    </Td>
                    <Td className="text-muted">{fmtRelative(a.last_login_at)}</Td>
                    <Td className="whitespace-nowrap text-right">
                      {a.id !== me.id && (
                        <>
                          <Button size="sm" variant="ghost" onClick={() => setEditing(a)}>Roles</Button>
                          <Button size="sm" variant="ghost" onClick={() => act(`/admins/${a.id}/revoke-sessions`)}>Sign out</Button>
                          {a.status === "active" ? (
                            <Button size="sm" variant="ghost" onClick={() => act(`/admins/${a.id}/disable`)}>Disable</Button>
                          ) : a.status === "disabled" ? (
                            <Button size="sm" variant="ghost" onClick={() => request(`/admins/${a.id}`, { method: "PATCH", body: { status: "active" } }).then(admins.reload).catch((e: Error) => setError(e.message))}>Enable</Button>
                          ) : null}
                        </>
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>

        <section className="if-card flex flex-col">
          <h2 className="t-title border-b border-line p-4 text-ink">Pending invitations</h2>
          {!invites.data ? <TableSkeleton rows={2} /> : invites.data.length === 0 ? <EmptyState title="No pending invitations" /> : (
            <Table>
              <thead><tr><Th>Email</Th><Th>Sent</Th><Th>Expires</Th><Th /></tr></thead>
              <tbody>
                {invites.data.map((i) => (
                  <Tr key={i.id}>
                    <Td>{i.email}</Td>
                    <Td className="text-muted">{fmtDate(i.created_at)}</Td>
                    <Td>{i.expired ? <Badge tone="danger">expired</Badge> : <span className="text-muted">{fmtRelative(i.expires_at)}</span>}</Td>
                    <Td className="text-right"><Button size="sm" variant="ghost" onClick={() => act(`/admins/invites/${i.id}`, "DELETE")}>Revoke</Button></Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </section>

        {inviting && <InviteDialog roles={roles.data ?? []} onClose={() => setInviting(false)} onDone={invites.reload} />}
        {editing && <RolesDialog admin={editing} roles={roles.data ?? []} onClose={() => setEditing(null)} onDone={admins.reload} />}
      </div>
    </RequirePermission>
  );
}

function RolePicker({ roles, value, onChange }: { roles: Role[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-[12.5px] font-medium text-ink">Roles</legend>
      {roles.map((r) => (
        <label key={r.id} className="flex items-start gap-2 text-[13px]">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={value.includes(r.id)}
            onChange={(e) => onChange(e.target.checked ? [...value, r.id] : value.filter((x) => x !== r.id))}
          />
          <span>
            <span className="font-medium text-ink">{r.name}</span>
            {r.description && <span className="block text-[12px] text-muted">{r.description}</span>}
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function InviteDialog({ roles, onClose, onDone }: { roles: Role[]; onClose: () => void; onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [roleIds, setRoleIds] = useState<string[]>([]);
  const [result, setResult] = useState<{ invite_link: string; emailed: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await request("/admins/invite", { method: "POST", body: { email, role_ids: roleIds } }));
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not invite.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title="Invite an admin" description="The link is valid for 48 hours and works once.">
      {result ? (
        <div className="flex flex-col gap-3">
          <p className="text-[13px] text-ink">
            {result.emailed ? "The invitation was emailed. You can also share this link directly:" : "No email server is set up, so share this link with them yourself:"}
          </p>
          <div className="flex items-center gap-2 rounded-lg bg-surface-soft p-2">
            <code className="min-w-0 flex-1 truncate font-mono text-[12px]">{result.invite_link}</code>
            <Button size="sm" variant="ghost" onClick={() => navigator.clipboard.writeText(result.invite_link)}><Copy className="size-4" /> Copy</Button>
          </div>
          <Button className="self-end" onClick={onClose}>Done</Button>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-3">
          <Field label="Email" htmlFor="inv-email"><Input id="inv-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <RolePicker roles={roles} value={roleIds} onChange={setRoleIds} />
          <InlineError message={error} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || roleIds.length === 0}>{busy ? "Inviting…" : "Send invitation"}</Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function RolesDialog({ admin, roles, onClose, onDone }: { admin: Admin; roles: Role[]; onClose: () => void; onDone: () => void }) {
  const [roleIds, setRoleIds] = useState(admin.roles.map((r) => r.id));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await request(`/admins/${admin.id}`, { method: "PATCH", body: { role_ids: roleIds } });
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title={`Roles for ${admin.full_name || admin.email}`} description="Takes effect on their next request.">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <RolePicker roles={roles} value={roleIds} onChange={setRoleIds} />
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy || roleIds.length === 0}>{busy ? "Saving…" : "Save roles"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
