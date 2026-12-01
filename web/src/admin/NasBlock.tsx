// NAS-sync op /beheer → Opslag (api/app/routers/admin_nas.py, api/app/nassync.py): gewone
// bestanden in twee richtingen met een map op de NAS. Aan of uit, hoe vaak, en per gebruiker de
// map en hoe de laatste ronde ging. Staat de sync stil (veiligheidsstop: veel verwijderingen of
// een lege map), dan kan de beheerder hier één keer bevestigen. Laadt pas op deze tab (lazy).
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const BASE = "/api/v1/admin/nas";

interface NasUser {
  user_id: string;
  display_name: string;
  email: string;
  folder: string | null;
  enabled: boolean;
  last_run_at: string | null;
  last_ok_at: string | null;
  last_error: string | null;
  held: string | null;
  stats: Record<string, unknown> | null;
}

interface View {
  available: boolean;
  dir: string | null;
  enabled: boolean;
  every_min: number;
  users: NasUser[];
}

/** De tellers van de laatste ronde als korte tekst: "3 naar de NAS, 1 naar het platform". */
export function statsText(stats: Record<string, unknown> | null): string {
  if (!stats) return "";
  const keys = ["naar_nas", "naar_platform", "conflicten", "prullenbak", "naar_verwijderd", "fouten"] as const;
  return keys
    .filter((k) => typeof stats[k] === "number" && (stats[k] as number) > 0)
    .map((k) => t(`admin.nas.stat.${k}`, { n: stats[k] as number }))
    .join(", ");
}

export default function NasBlock(): JSX.Element | null {
  const [view, setView] = useState<View | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [folders, setFolders] = useState<Record<string, string>>({});

  const reload = useCallback(async () => setView(await api.request<View>("GET", BASE)), []);

  useEffect(() => {
    reload().catch((e) => setError(errorText(e)));
  }, [reload]);

  async function run(key: string, fn: () => Promise<string | null>) {
    setBusy(key);
    try {
      const message = await fn();
      setError(null);
      if (message) toast(message, { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  if (view === null) return error ? <p role="alert">{error}</p> : null;

  return (
    <section aria-labelledby="admin-nas" data-admin="nas">
      <div className="admin-head">
        <h3 id="admin-nas">{t("admin.nas.title")}</h3>
      </div>
      <p className="muted">{t("admin.nas.intro")}</p>
      {!view.available ? (
        <p>{t("admin.nas.unavailable")}</p>
      ) : (
        <div className="stack">
          <p className="muted">{t("admin.nas.dir", { dir: view.dir ?? "" })}</p>
          <label>
            <input type="checkbox" checked={view.enabled} onChange={(e) => setView({ ...view, enabled: e.target.checked })} />{" "}
            {t("admin.nas.enabled")}
          </label>
          <Field label={t("admin.nas.every")}>
            {(c) => (
              <input
                {...c}
                type="number"
                min={1}
                max={1440}
                name="nas-every"
                value={view.every_min}
                onChange={(e) => setView({ ...view, every_min: Number(e.target.value) })}
              />
            )}
          </Field>
          <div className="toolbar">
            <Button
              variant="primary"
              busy={busy === "save"}
              onClick={() =>
                void run("save", async () => {
                  setView(await api.request<View>("PUT", BASE, { enabled: view.enabled, every_min: view.every_min }));
                  return t("admin.nas.saved");
                })
              }
            >
              {t("admin.nas.save")}
            </Button>
            <Button
              busy={busy === "run"}
              onClick={() =>
                void run("run", async () => {
                  await api.request<void>("POST", `${BASE}/run`);
                  return t("admin.nas.started");
                })
              }
            >
              {t("admin.nas.runNow")}
            </Button>
          </div>
          <h4>{t("admin.nas.users")}</h4>
          <ul className="stack" data-admin="nas-users">
            {view.users.map((u) => {
              const folder = folders[u.user_id] ?? u.folder ?? "";
              const save = (enabled: boolean) =>
                void run(`user-${u.user_id}`, async () => {
                  setView(
                    await api.request<View>("PUT", `${BASE}/users/${encodeURIComponent(u.user_id)}`, {
                      enabled,
                      folder: folder.trim() || null,
                    }),
                  );
                  return null;
                });
              return (
                <li key={u.user_id} data-user={u.email}>
                  <label>
                    <input type="checkbox" checked={u.enabled} onChange={(e) => save(e.target.checked)} />{" "}
                    <strong>{u.display_name}</strong> <span className="muted">{u.email}</span>
                  </label>
                  <Field label={t("admin.nas.folder")}>
                    {(c) => (
                      <input
                        {...c}
                        name={`nas-folder-${u.user_id}`}
                        placeholder={t("admin.nas.folderDefault")}
                        value={folder}
                        onChange={(e) => setFolders({ ...folders, [u.user_id]: e.target.value })}
                        onBlur={() => u.enabled && folder !== (u.folder ?? "") && save(true)}
                      />
                    )}
                  </Field>
                  {u.held && (
                    <p role="alert">
                      {t("admin.nas.held", { reason: u.held })}{" "}
                      <Button
                        busy={busy === `confirm-${u.user_id}`}
                        onClick={() =>
                          void run(`confirm-${u.user_id}`, async () => {
                            await api.request<void>("POST", `${BASE}/users/${encodeURIComponent(u.user_id)}/confirm`);
                            return t("admin.nas.confirmed");
                          })
                        }
                      >
                        {t("admin.nas.confirm")}
                      </Button>
                    </p>
                  )}
                  {u.last_run_at && (
                    <p className="muted">
                      {t("admin.nas.last", { when: fmt.dateTime(u.last_run_at) })}
                      {statsText(u.stats) && ` · ${statsText(u.stats)}`}
                    </p>
                  )}
                  {u.last_error && <p className="muted">{t("admin.nas.error", { error: u.last_error })}</p>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
