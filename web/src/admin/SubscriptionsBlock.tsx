// Alle agenda-abonnementen op /beheer/beveiliging (BACKLOG punt 40): welke adressen de server
// elk uur ophaalt, van wie, en of dat lukt; de fouten bovenaan. Weghalen kan hier ook. De API
// staat in api/app/routers/admin_agenda.py.
// Bugfixronde 1 van 8/12: een fout van recycleapp.be zonder uitleg. Nu: de bron in gewone taal
// (Afvalkalender in plaats van afval:recycleapp?…), "Opnieuw proberen" bij een fout, en een
// mislukte poging (nooit iets opgehaald) herkenbaar, met één knop om ze op te ruimen.
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";

const URL = "/api/v1/admin/agenda/subscriptions";

export interface AdminSubscription {
  id: string;
  name: string;
  url: string;
  owner_name: string;
  owner_email: string;
  items: number;
  refreshed_at: string | null;
  refresh_error: string | null;
  /** Het schema van een bron van een plugin ("afval" = de afvalkalender), anders null. */
  plugin?: string | null;
  /** Nooit iets opgehaald en een fout: een mislukte poging. */
  stale?: boolean;
}

interface Page {
  subscriptions: AdminSubscription[];
  failing: number;
  stale?: number;
}

/** Waar het abonnement vandaan komt: het adres, of de plugin in gewone taal. */
export function subscriptionSource(s: Pick<AdminSubscription, "url" | "plugin">): string {
  if (s.plugin === "afval") return t("admin.subscriptions.sourceWaste");
  if (s.plugin) return t("admin.subscriptions.sourcePlugin", { plugin: s.plugin });
  return s.url;
}

/** De stand van één abonnement in gewone taal. */
export function subscriptionState(s: Pick<AdminSubscription, "refreshed_at" | "refresh_error" | "stale">): string {
  if (s.refresh_error && s.stale) return t("admin.subscriptions.failedNever", { error: s.refresh_error });
  if (s.refresh_error) return t("admin.subscriptions.failed", { error: s.refresh_error });
  if (!s.refreshed_at) return t("admin.subscriptions.never");
  return t("admin.subscriptions.ok", { when: fmt.dateTime(s.refreshed_at) });
}

export default function SubscriptionsBlock(): JSX.Element {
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

  async function retry(s: AdminSubscription) {
    setBusy(s.id);
    try {
      const row = await api.request<AdminSubscription>("POST", `${URL}/${s.id}/refresh`);
      if (row.refresh_error) toast(t("admin.subscriptions.stillFailing", { name: s.name }), { kind: "error" });
      else toast(t("admin.subscriptions.refreshed", { name: s.name }));
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function cleanup(count: number) {
    const yes = await confirm({
      title: t("admin.subscriptions.cleanup"),
      message: t("admin.subscriptions.confirmCleanup", { n: count }),
      confirm: t("admin.subscriptions.cleanup"),
      danger: true,
    });
    if (!yes) return;
    setBusy("cleanup");
    try {
      const r = await api.request<{ removed: number }>("POST", `${URL}/cleanup`);
      toast(t("admin.subscriptions.cleaned", { n: r.removed }));
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function remove(s: AdminSubscription) {
    const yes = await confirm({
      title: t("admin.subscriptions.remove"),
      message: t("admin.subscriptions.confirmRemove", { name: s.name, owner: s.owner_name }),
      confirm: t("admin.subscriptions.remove"),
      danger: true,
    });
    if (!yes) return;
    setBusy(s.id);
    try {
      await api.request<void>("DELETE", `${URL}/${s.id}`);
      toast(t("admin.subscriptions.removed", { name: s.name }));
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-labelledby="admin-subscriptions-title" data-admin="subscriptions">
      <h2 id="admin-subscriptions-title">
        {t("admin.subscriptions.title")}
        {page && page.failing > 0 && (
          <>
            {": "}
            <span className="badge down">{t("admin.subscriptions.failing", { count: String(page.failing) })}</span>
          </>
        )}
      </h2>
      <p className="muted">{t("admin.subscriptions.intro")}</p>
      {page && (page.stale ?? 0) > 0 && (
        <p className="admin-subscriptions-stale" data-subscriptions="stale">
          {t("admin.subscriptions.staleText", { n: page.stale ?? 0 })}{" "}
          <Button variant="danger" busy={busy === "cleanup"} disabled={busy !== null} onClick={() => void cleanup(page.stale ?? 0)}>
            {t("admin.subscriptions.cleanup")}
          </Button>
        </p>
      )}
      {page && page.subscriptions.length === 0 && <p className="muted">{t("admin.subscriptions.empty")}</p>}
      {page && page.subscriptions.length > 0 && (
        <div className="table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>{t("admin.subscriptions.what")}</th>
                <th>{t("admin.links.owner")}</th>
                <th>{t("admin.subscriptions.state")}</th>
                <th>
                  <span className="sr-only">{t("admin.subscriptions.remove")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {page.subscriptions.map((s) => (
                <tr key={s.id} data-failing={s.refresh_error ? "" : undefined} data-stale={s.stale ? "" : undefined}>
                  <td className="wrap">
                    {s.name} <span className="muted">({t("admin.subscriptions.items", { count: String(s.items), n: s.items })})</span>
                    <br />
                    <span className="muted" title={s.plugin ? s.url : undefined}>
                      {subscriptionSource(s)}
                    </span>
                  </td>
                  <td>
                    {s.owner_name} <span className="muted">{s.owner_email}</span>
                  </td>
                  <td className="wrap" role={s.refresh_error ? "status" : undefined}>
                    {subscriptionState(s)}
                  </td>
                  <td className="actions">
                    {s.refresh_error && (
                      <Button
                        busy={busy === s.id}
                        disabled={busy !== null}
                        aria-label={`${t("admin.subscriptions.retry")}: ${s.name}`}
                        onClick={() => void retry(s)}
                      >
                        {t("admin.subscriptions.retry")}
                      </Button>
                    )}
                    <Button
                      variant="danger"
                      busy={busy === s.id}
                      disabled={busy !== null}
                      aria-label={`${t("admin.subscriptions.remove")}: ${s.name}`}
                      onClick={() => void remove(s)}
                    >
                      {t("admin.subscriptions.remove")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
