// Alle openbare links op /beheer/beveiliging (BACKLOG punt 22): van wie, naar wat, met wachtwoord
// of vervaldatum, en intrekken. De API staat in api/app/routers/admin_links.py; het adres (de
// token) geeft die bewust niet.
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";

const URL = "/api/v1/admin/links";

export interface AdminLink {
  id: string;
  node_id: string;
  node_name: string;
  node_kind: string;
  owner_id: string;
  owner_name: string;
  owner_email: string;
  permission: "read" | "upload";
  label: string | null;
  has_password: boolean;
  created_at: string;
  expires_at: string | null;
  expired: boolean;
}

interface Page {
  links: AdminLink[];
  more: boolean;
}

/** Wat er naast de soort staat: met wachtwoord, verlopen. */
export function linkNotes(l: Pick<AdminLink, "has_password" | "expired">): string[] {
  const notes: string[] = [];
  if (l.has_password) notes.push(t("admin.links.password"));
  if (l.expired) notes.push(t("admin.links.expired"));
  return notes;
}

export default function LinksBlock(): JSX.Element {
  const [page, setPage] = useState<Page | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setPage(await api.request<Page>("GET", URL));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(l: AdminLink) {
    const yes = await confirm({
      title: t("admin.links.revoke"),
      message: t("admin.links.confirmRevoke", { name: l.node_name, owner: l.owner_name }),
      confirm: t("admin.links.revoke"),
      danger: true,
    });
    if (!yes) return;
    setBusy(l.id);
    try {
      await api.request<void>("DELETE", `${URL}/${l.id}`);
      toast(t("admin.links.revoked", { name: l.node_name }));
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-labelledby="admin-links-title" data-admin="links">
      <h2 id="admin-links-title">{t("admin.links.title")}</h2>
      <p className="muted">{t("admin.links.intro")}</p>
      {page && page.links.length === 0 && <p className="muted">{t("admin.links.empty")}</p>}
      {page && page.links.length > 0 && (
        <div>
          <table className="admin-table">
            <thead>
              <tr>
                <th>{t("admin.links.what")}</th>
                <th>{t("admin.links.owner")}</th>
                <th>{t("admin.links.kind")}</th>
                <th>{t("admin.links.since")}</th>
                <th>{t("admin.links.until")}</th>
                <th>
                  <span className="sr-only">{t("admin.links.revoke")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {page.links.map((l) => (
                <tr key={l.id} data-expired={l.expired || undefined}>
                  <td>
                    {l.node_name}
                    {l.label && <span className="muted"> · {l.label}</span>}
                  </td>
                  <td>
                    {l.owner_name} <span className="muted">{l.owner_email}</span>
                  </td>
                  <td>
                    {t(l.permission === "upload" ? "admin.links.upload" : "admin.links.read")}
                    {linkNotes(l).length > 0 && <span className="muted"> ({linkNotes(l).join(", ")})</span>}
                  </td>
                  <td>{fmt.date(l.created_at)}</td>
                  <td>{l.expires_at ? fmt.date(l.expires_at) : t("admin.links.never")}</td>
                  <td>
                    <Button
                      variant="danger"
                      busy={busy === l.id}
                      aria-label={`${t("admin.links.revoke")}: ${l.node_name}`}
                      onClick={() => void revoke(l)}
                    >
                      {t("admin.links.revoke")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {page?.more && <p className="muted">{t("admin.links.more")}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
