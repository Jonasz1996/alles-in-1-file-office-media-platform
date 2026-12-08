// Beschadigde bestanden op /beheer → Media (bugfixronde 1 van 8/12, "zelfherstel"): bestanden
// waarvan de opslag stukken mist (leesfout EIO). Ze spelen niet af; de app meldt ze één keer
// (belletje en ntfy-media) en haalt ze vanzelf opnieuw via Film/serie downloaden, tenzij er te
// veel tegelijk zijn (dan staat dat op pauze). Hier: de lijst, Herstellen per bestand of alles,
// automatisch herstellen aan of uit, en wat er laatst hersteld is. De melding linkt naar
// #beschadigd. API: api/app/media/integrity.py, GET /api/v1/admin/media/damaged.
import { type JSX, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import { usePolling } from "./usePolling";

export interface DamagedFile {
  sha: string;
  node_id: string;
  name: string;
  label: string;
  found_at: string;
  library_id: string | null;
  library: string | null;
  repairing: boolean;
}

export interface DamagedRepair {
  sha: string;
  name: string;
  result: "searching" | "readable" | "gone" | "manual" | string;
  reason: string | null;
  at: string;
}

export interface DamagedView {
  files: DamagedFile[];
  total: number;
  auto: boolean;
  paused: boolean;
  checking: number;
  repairs: DamagedRepair[];
}

const BASE = "/api/v1/admin/media/damaged";
const RESULTS = ["searching", "readable", "gone", "manual"];
const REASONS = ["no_library", "downloads_off", "not_video", "no_tmdb"];
const SHOWN_REPAIRS = 10;

export function repairText(r: Pick<DamagedRepair, "result" | "reason">): string {
  const result = RESULTS.includes(r.result) ? r.result : "manual";
  const base = t(`admin.media.damaged.results.${result}` as MessageKey);
  if (result !== "manual" || !r.reason || !REASONS.includes(r.reason)) return base;
  return `${base}: ${t(`admin.media.damaged.reasons.${r.reason}` as MessageKey)}`;
}

function subscribeHash(cb: () => void): () => void {
  window.addEventListener("popstate", cb);
  window.addEventListener("hashchange", cb);
  return () => {
    window.removeEventListener("popstate", cb);
    window.removeEventListener("hashchange", cb);
  };
}

export default function DamagedBlock(): JSX.Element {
  const load = useCallback((signal: AbortSignal) => api.request<DamagedView>("GET", BASE, undefined, { signal }), []);
  const polled = usePolling(load, 15000, { timeoutMs: 20000 });
  const view = polled.data;
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const hash = useSyncExternalStore(
    subscribeHash,
    () => window.location.hash,
    () => "",
  );
  // De melding linkt naar #beschadigd: de router kijkt niet naar de hash, dus zelf scrollen
  const loaded = view !== null;
  useEffect(() => {
    if (hash === "#beschadigd" && loaded) heading.current?.scrollIntoView({ block: "start" });
  }, [hash, loaded]);

  async function run(key: string, fn: () => Promise<string | null>): Promise<void> {
    setBusy(key);
    try {
      const message = await fn();
      setError(null);
      if (message) toast(message, { kind: "ok" });
      await polled.reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function repair(shas: string[] | null): Promise<string> {
    const done = await api.request<{ queued: number }>("POST", `${BASE}/repair`, shas === null ? {} : { shas });
    return done.queued > 0
      ? t("admin.media.damaged.queued", { n: done.queued })
      : t("admin.media.damaged.nothingQueued");
  }

  async function repairAll(): Promise<void> {
    const yes = await confirm({
      title: t("admin.media.damaged.repairAllTitle"),
      message: t("admin.media.damaged.repairAllText"),
      confirm: t("admin.media.damaged.repairAll"),
    });
    if (!yes) return;
    await run("all", () => repair(null));
  }

  const files = view?.files ?? [];
  const more = view ? Math.max(0, view.total - files.length) : 0;
  return (
    <section id="beschadigd" aria-labelledby="admin-media-damaged" data-media="damaged">
      <div className="admin-head">
        <h3 id="admin-media-damaged" ref={heading} tabIndex={-1}>
          {t("admin.media.damaged.title")}
          {view && view.total > 0 && (
            <>
              {" "}
              <span className="badge degraded" data-damaged="count">
                {fmt.number(view.total)}
              </span>
            </>
          )}
        </h3>
        {view && (
          <label>
            <input
              type="checkbox"
              checked={view.auto}
              disabled={busy !== null}
              data-damaged="auto"
              onChange={(e) => {
                const auto = e.target.checked;
                void run("auto", async () => {
                  await api.request<DamagedView>("PUT", `${BASE}/auto`, { auto });
                  return t(auto ? "admin.media.damaged.autoOn" : "admin.media.damaged.autoOff");
                });
              }}
            />{" "}
            {t("admin.media.damaged.auto")}
          </label>
        )}
        {files.length > 0 && (
          <Button busy={busy === "all"} disabled={busy !== null && busy !== "all"} data-damaged="repair-all" onClick={() => void repairAll()}>
            {t("admin.media.damaged.repairAll")}
          </Button>
        )}
      </div>
      <p className="muted">{t("admin.media.damaged.hint")}</p>
      {polled.error !== null && !view && <p role="alert">{errorText(polled.error)}</p>}
      {error && <p role="alert">{error}</p>}
      {view?.paused && (
        <p role="status" className="badge degraded" data-damaged="paused">
          {t("admin.media.damaged.paused")}
        </p>
      )}
      {view && view.checking > 0 && (
        <p className="muted" data-damaged="checking">
          {t("admin.media.damaged.checking", { n: view.checking })}
        </p>
      )}
      {view && files.length === 0 && <p className="muted">{t("admin.media.damaged.none")}</p>}
      {files.length > 0 && (
        <div className="table-wrap">
          <table data-damaged="files">
            <thead>
              <tr>
                <th>{t("admin.media.damaged.file")}</th>
                <th className="wide-only">{t("admin.media.damaged.library")}</th>
                <th className="wide-only">{t("admin.media.damaged.found")}</th>
                <th>
                  <span className="sr-only">{t("admin.media.damaged.repair")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {files.map((f) => (
                <tr key={f.node_id} data-sha={f.sha}>
                  <td className="wrap">
                    {f.label}
                    {f.label !== f.name && <p className="muted">{f.name}</p>}
                  </td>
                  <td className="wide-only">{f.library ?? <span className="muted">{t("admin.media.damaged.noLibrary")}</span>}</td>
                  <td className="wide-only">{fmt.dateTime(f.found_at)}</td>
                  <td>
                    {f.repairing ? (
                      <span className="muted">{t("admin.media.damaged.repairing")}</span>
                    ) : (
                      <Button
                        busy={busy === f.sha}
                        disabled={busy !== null && busy !== f.sha}
                        aria-label={t("admin.media.damaged.repairLabel", { name: f.label })}
                        onClick={() => void run(f.sha, () => repair([f.sha]))}
                      >
                        {t("admin.media.damaged.repair")}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {more > 0 && <p className="muted">{t("admin.media.damaged.more", { n: more })}</p>}
      {view && view.repairs.length > 0 && (
        <details data-damaged="repairs">
          <summary>{t("admin.media.damaged.recent")}</summary>
          <ul>
            {view.repairs.slice(0, SHOWN_REPAIRS).map((r) => (
              <li key={`${r.sha}-${r.at}`}>
                <time dateTime={r.at}>{fmt.dateTime(r.at)}</time> {r.name}: {repairText(r)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
