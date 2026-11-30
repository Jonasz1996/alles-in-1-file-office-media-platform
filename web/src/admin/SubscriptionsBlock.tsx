// Alle agenda-abonnementen op /beheer/beveiliging (BACKLOG punt 40): welke adressen de server
// elk uur ophaalt, van wie, en of dat lukt; de fouten bovenaan. Weghalen kan hier ook. De API
// staat in api/app/routers/admin_agenda.py.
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
}

interface Page {
  subscriptions: AdminSubscription[];
  failing: number;
}

/** De stand van één abonnement in gewone taal. */
export function subscriptionState(s: Pick<AdminSubscription, "refreshed_at" | "refresh_error">): string {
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
      {page && page.subscriptions.length === 0 && <p className="muted">{t("admin.subscriptions.empty")}</p>}
      {page && page.subscriptions.length > 0 && (
        <div>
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
                <tr key={s.id} data-failing={s.refresh_error ? "" : undefined}>
                  <td>
                    {s.name} <span className="muted">({t("admin.subscriptions.items", { count: String(s.items) })})</span>
                    <br />
                    <span className="muted">{s.url}</span>
                  </td>
                  <td>
                    {s.owner_name} <span className="muted">{s.owner_email}</span>
                  </td>
                  <td role={s.refresh_error ? "status" : undefined}>{subscriptionState(s)}</td>
                  <td>
                    <Button
                      variant="danger"
                      busy={busy === s.id}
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
