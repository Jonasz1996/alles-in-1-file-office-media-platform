// Beheer → Over & updates (plugin updates, docs/updates.md): de versie van deze installatie,
// releases van GitHub met hun notities, bijwerken met één klik (alleen zonder ClusterForge), links
// naar de documentatie en de knoppen "Sponsor on GitHub" en "Buy me a coffee" (Jonas 14/12; alleen
// als het adres is ingevuld, nooit een pop-up). Eigen chunk: met de plugin uit laadt de browser hier niets van.

import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import "./updates.css";

const API = "/api/v1/updates";

export interface UpdateStatus {
  state: "bezig" | "gelukt" | "teruggerold" | "afgebroken" | "mislukt";
  stap?: string;
  van?: string;
  naar?: string;
  begin?: string;
  einde?: string;
}

export interface Overview {
  version: string;
  commit: string;
  build_date: string;
  mode: "standalone" | "cluster";
  managed_by: "clusterforge" | null;
  clusterforge_url: string;
  releases_repo: string;
  releases_url: string;
  docs_url: string;
  /** Een oude server stuurt hem niet */
  sponsor_url?: string;
  coffee_url: string;
  self_update: boolean;
  origin_repo: string;
  origin_differs: boolean;
  running: boolean;
  status: UpdateStatus | null;
}

export interface Release {
  tag: string;
  name: string;
  notes: string;
  published_at: string | null;
  url: string;
  prerelease: boolean;
  newer: boolean;
  branch: string;
}

interface Releases {
  releases: Release[];
  latest: Release | null;
  checked_at: string | null;
  error: string | null;
}

const STEPS = ["voorbereiden", "backup", "bijwerken", "controle", "terugrollen"] as const;

/** De tekst bij de laatste update (of de aanvraag die nog niet is opgepikt). */
export function statusText(o: Pick<Overview, "running" | "status">): string | null {
  const s = o.status;
  if (o.running && (!s || s.state !== "bezig")) return t("updates.states.wachten");
  if (!s) return null;
  if (s.state === "bezig") {
    const step = STEPS.find((x) => x === s.stap);
    return t("updates.states.bezig", { stap: step ? t(`updates.steps.${step}`) : (s.stap ?? "") });
  }
  if (s.state === "gelukt") return t("updates.states.gelukt", { naar: s.naar ?? "" });
  if (s.state === "teruggerold") return t("updates.states.teruggerold", { van: (s.van ?? "").slice(0, 7) });
  if (s.state === "afgebroken") return t("updates.states.afgebroken");
  return t("updates.states.mislukt");
}

/** De release voor de stappen in ClusterForge: de nieuwste nieuwere, anders de nieuwste. */
export function cfTarget(rel: Pick<Releases, "latest" | "releases"> | null): Release | null {
  return rel?.latest ?? rel?.releases[0] ?? null;
}

/** Onder ClusterForge: geen knop, wel een waarschuwing en de exacte stappen in ClusterForge, met
 * de tag en de branch van de nieuwste release ingevuld (menupaden uit ClusterForge main). */
function ClusterForgeSteps({ o, target }: { o: Overview; target: Release | null }): JSX.Element {
  const tag = target?.tag ?? "<tag>";
  return (
    <div className="updates-managed" role="note" data-admin="updates-clusterforge">
      <p className="updates-warning">
        <strong>{t("updates.managedWarning")}</strong>
      </p>
      <p className="muted">{t("updates.managedText")}</p>
      <h3>{target ? t("updates.cfSteps", { tag }) : t("updates.cfStepsNone")}</h3>
      {target && (
        <dl className="updates-facts">
          <dt>{t("updates.cfTag")}</dt>
          <dd>
            <code>{target.tag}</code>
          </dd>
          {target.branch && (
            <>
              <dt>{t("updates.cfBranch")}</dt>
              <dd>
                <code>{target.branch}</code>
              </dd>
            </>
          )}
        </dl>
      )}
      <ol className="updates-steps">
        <li>{t("updates.cf.dump", { db: "platform" })}</li>
        <li>{t("updates.cf.spec", { tag })}</li>
        {o.releases_repo && <li>{t("updates.cf.repo", { repo: `https://github.com/${o.releases_repo}.git` })}</li>}
        <li>{t("updates.cf.commands", { tag })}</li>
        <li>{t("updates.cf.run")}</li>
        <li>{t("updates.cf.reload")}</li>
      </ol>
      <p className="muted">{t("updates.cf.back")}</p>
      {o.clusterforge_url && (
        <a href={o.clusterforge_url} target="_blank" rel="noreferrer">
          {t("updates.openClusterForge")}
        </a>
      )}
    </div>
  );
}

function Links({ o }: { o: Overview }): JSX.Element | null {
  if (!o.docs_url && !o.releases_url && !o.coffee_url && !o.sponsor_url) return null;
  return (
    <section aria-labelledby="updates-links" data-admin="updates-links">
      <h2 id="updates-links">{t("updates.links")}</h2>
      <ul className="updates-links">
        {o.docs_url && (
          <li>
            <a href={o.docs_url} target="_blank" rel="noreferrer">
              {t("updates.docs")}
            </a>
          </li>
        )}
        {o.releases_url && (
          <li>
            <a href={o.releases_url} target="_blank" rel="noreferrer">
              {t("updates.allReleases")}
            </a>
          </li>
        )}
      </ul>
      {(o.sponsor_url || o.coffee_url) && (
        <div className="updates-support">
          <p className="muted">{t("updates.coffeeText")}</p>
          <p className="updates-support-buttons">
            {o.sponsor_url && (
              <a className="btn" href={o.sponsor_url} target="_blank" rel="noreferrer noopener" data-support="sponsor">
                💖 {t("updates.sponsor")}
              </a>
            )}
            {o.coffee_url && (
              <a className="btn" href={o.coffee_url} target="_blank" rel="noreferrer noopener" data-support="coffee">
                ☕ {t("updates.coffee")}
              </a>
            )}
          </p>
        </div>
      )}
    </section>
  );
}

export default function UpdatesTab(): JSX.Element {
  const [o, setO] = useState<Overview | null>(null);
  const [rel, setRel] = useState<Releases | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [log, setLog] = useState<string[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      setO(await api.request<Overview>("GET", API));
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  const check = useCallback(async (fresh: boolean) => {
    setChecking(true);
    try {
      const r = await api.request<Releases>("GET", `${API}/releases${fresh ? "?vernieuwen=1" : ""}`);
      setRel(r);
      setError(null);
      setOpen((cur) => cur ?? r.latest?.tag ?? null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
    void check(false);
  }, [loadOverview, check]);

  // Tijdens een update: elke 5 s de stand (het platform is even weg; fouten negeren)
  useEffect(() => {
    if (!o?.running) return;
    const id = window.setInterval(() => {
      api
        .request<Overview>("GET", API)
        .then(setO)
        .catch(() => undefined);
    }, 5000);
    return () => window.clearInterval(id);
  }, [o?.running]);

  async function update(r: Release) {
    const yes = await confirm({
      title: t("updates.updateTitle", { tag: r.tag }),
      message: t("updates.updateText"),
      confirm: t("updates.updateConfirm"),
    });
    if (!yes) return;
    try {
      await api.request("POST", `${API}/start`, { tag: r.tag });
      await loadOverview();
    } catch (e) {
      toast(errorText(e));
    }
  }

  async function toggleLog() {
    if (log) {
      setLog(null);
      return;
    }
    try {
      setLog((await api.request<{ lines: string[] }>("GET", `${API}/log`)).lines);
    } catch (e) {
      toast(errorText(e));
    }
  }

  if (!o) return <p>{error ?? t("common.loading")}</p>;
  const text = statusText(o);
  const canUpdate = o.managed_by === null && o.self_update && !o.running;

  return (
    <div className="updates">
      <section aria-labelledby="updates-current" data-admin="updates-current">
        <h2 id="updates-current">{t("updates.current")}</h2>
        <dl className="updates-facts">
          <dt>{t("updates.version")}</dt>
          <dd>{o.version}</dd>
          <dt>{t("updates.commit")}</dt>
          <dd>
            <code title={o.commit || undefined}>{o.commit ? o.commit.slice(0, 12) : t("updates.unknown")}</code>
          </dd>
          <dt>{t("updates.buildDate")}</dt>
          <dd>{o.build_date ? fmt.dateTime(o.build_date) : t("updates.unknown")}</dd>
          <dt>{t("updates.mode")}</dt>
          <dd>{o.mode === "cluster" ? t("updates.modeCluster") : t("updates.modeStandalone")}</dd>
        </dl>
        {o.managed_by === "clusterforge" && <ClusterForgeSteps o={o} target={cfTarget(rel)} />}
        {o.managed_by === null && !o.self_update && <p className="muted">{t("updates.noUpdater")}</p>}
        {o.managed_by === null && o.origin_differs && (
          <p className="muted">{t("updates.originDiffers", { origin: o.origin_repo, repo: o.releases_repo })}</p>
        )}
        {text && (
          <p className="updates-status" role="status">
            <strong>{t("updates.status")}:</strong> {text}{" "}
            <Button variant="ghost" onClick={() => void toggleLog()}>
              {log ? t("updates.hideLog") : t("updates.showLog")}
            </Button>
          </p>
        )}
        {log && (
          <pre className="updates-log" aria-label={t("updates.log")}>
            {log.join("\n")}
          </pre>
        )}
      </section>

      <section aria-labelledby="updates-releases" data-admin="updates-releases">
        <h2 id="updates-releases">{t("updates.releases")}</h2>
        <p className="updates-check">
          {rel?.latest ? (
            <strong>{t("updates.newAvailable", { tag: rel.latest.tag })}</strong>
          ) : rel && !rel.error && rel.releases.length > 0 ? (
            <span>{t("updates.upToDate")}</span>
          ) : null}{" "}
          <Button variant="ghost" disabled={checking} onClick={() => void check(true)}>
            {checking ? t("updates.checking") : t("updates.check")}
          </Button>
          {rel?.checked_at && <span className="muted"> {t("updates.checkedAt", { time: fmt.time(rel.checked_at) })}</span>}
        </p>
        {error && <p className="error">{error}</p>}
        {rel?.error === "no_source" && <p className="muted">{t("updates.noSource")}</p>}
        {rel && !rel.error && rel.releases.length === 0 && <p className="muted">{t("updates.noReleases")}</p>}
        <ul className="updates-list">
          {rel?.releases.map((r) => (
            <li key={r.tag} className={r.newer ? "newer" : undefined}>
              <button
                type="button"
                className="updates-release"
                aria-expanded={open === r.tag}
                onClick={() => setOpen(open === r.tag ? null : r.tag)}
              >
                <strong>{r.name}</strong> <code>{r.tag}</code>
                {r.prerelease && <span className="badge">{t("updates.pre")}</span>}
                {r.newer && <span className="badge accent">{t("updates.newer")}</span>}
                {r.tag.replace(/^v/, "") === o.version && <span className="badge">{t("updates.installed")}</span>}
                {r.published_at && <span className="muted"> · {fmt.date(r.published_at)}</span>}
              </button>
              {open === r.tag && (
                <div className="updates-notes">
                  <h3 className="sr-only">{t("updates.notes")}</h3>
                  {r.notes ? <pre>{r.notes}</pre> : <p className="muted">{t("updates.noNotes")}</p>}
                  <p>
                    {r.url && (
                      <a href={r.url} target="_blank" rel="noreferrer">
                        {t("updates.onGitHub")}
                      </a>
                    )}{" "}
                    {r.newer && canUpdate && (
                      <Button onClick={() => void update(r)}>{t("updates.update", { tag: r.tag })}</Button>
                    )}
                  </p>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <Links o={o} />
    </div>
  );
}
