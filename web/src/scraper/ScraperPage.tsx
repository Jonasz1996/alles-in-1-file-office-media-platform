// /webscraper (plugin webscraper, docs/webscraper.md): de Harvester-vervanger.
// - /webscraper: de opdrachten links, rechts de gekozen opdracht;
// - /webscraper/snel: snel scrapen zonder instellen, zoals Instant Data Scraper (Instant.tsx);
// - /webscraper/nieuw: een nieuwe opdracht (Editor.tsx), ook een sitemap met eigen regels zoals
//   WebScraper.io (Sitemap.tsx);
// - /webscraper/:id: de resultaten, met de tabbladen opzet, geschiedenis en delen.
// Een eigen chunk, alleen als de plugin aan staat.

import { type ChangeEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { API, copyText, download, errorLabel, fileName, intervalLabel, type Item, type Job, type Run, safeUrl, show, statusLabel } from "./api";
import { Cell } from "./Cell";
import { Editor } from "./Editor";
import { Instant } from "./Instant";
import "./scraper.css";
import { ToolsTabs } from "../tools/ToolsTabs";

const TABS = ["", "opzet", "geschiedenis", "delen"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABEL = { "": "results", opzet: "setup", geschiedenis: "runs", delen: "share" } as const;

export default function ScraperPage({ params }: RouteProps): JSX.Element {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.request<{ items: Job[] }>("GET", `${API}/jobs`).then(
      (r) => setJobs(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);
  useReloadOn((e) => e.type === "webscraper", load, 300);

  const id = params.id ?? "";
  const creating = id === "nieuw";
  const quick = id === "snel";
  const current = !creating && !quick && id ? (jobs?.find((j) => j.id === id) ?? null) : null;

  async function importDefs(e: ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0];
    e.target.value = "";
    if (!picked) return;
    let body: unknown;
    try {
      const parsed: unknown = JSON.parse(await picked.text());
      // Een lijst, ons eigen bestand ({jobs}) of één sitemap van WebScraper.io (Export Sitemap)
      const single = typeof parsed === "object" && parsed !== null && !Array.isArray(parsed) && !("jobs" in parsed);
      body = Array.isArray(parsed) ? { jobs: parsed } : single ? { jobs: [parsed] } : parsed;
    } catch {
      toast(t("webscraper.defs.bad"), { kind: "error" });
      return;
    }
    try {
      const r = await api.request<{ added: number; errors: { name: string; code: string }[] }>("POST", `${API}/definitions`, body);
      toast(t("webscraper.defs.done", { n: r.added }));
      if (r.errors.length) toast(t("webscraper.defs.skipped", { names: r.errors.map((x) => x.name || "?").join(", ") }), { kind: "error" });
      load();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    }
  }

  return (
    <main className="wide scraper-page">
      <PageTitle
        actions={
          <>
            {!quick && (
              <>
                <Button variant="primary" onClick={() => navigate("/webscraper/snel")}>
                  {t("webscraper.instant.open")}
                </Button>{" "}
              </>
            )}
            <Button onClick={() => navigate("/webscraper/nieuw")}>{t("webscraper.add")}</Button>{" "}
            {jobs && jobs.length > 0 && (
              <Button variant="ghost" onClick={() => void download(`${API}/definitions`, "webscraper-opdrachten.json").catch((e) => toast(errorText(e), { kind: "error" }))}>
                {t("webscraper.defs.export")}
              </Button>
            )}{" "}
            <Button variant="ghost" onClick={() => file.current?.click()}>
              {t("webscraper.defs.import")}
            </Button>
            <input ref={file} type="file" accept="application/json,.json" hidden onChange={(e) => void importDefs(e)} />
          </>
        }
      >
        {t("webscraper.title")}
      </PageTitle>
      <ToolsTabs current="webscraper" />
      {quick && (
        <section className="scraper-quick">
          <h2>{t("webscraper.instant.open")}</h2>
          <Instant
            onSaved={(saved) => {
              load();
              navigate(`/webscraper/${saved.id}`);
            }}
          />
        </section>
      )}
      {!quick && jobs === null && <Spinner />}
      {!quick && jobs?.length === 0 && !creating && (
        <EmptyState
          icon="list"
          title={t("webscraper.title")}
          action={
            <>
              <Button variant="primary" onClick={() => navigate("/webscraper/snel")}>
                {t("webscraper.instant.open")}
              </Button>{" "}
              <Button onClick={() => navigate("/webscraper/nieuw")}>{t("webscraper.add")}</Button>
            </>
          }
        >
          {t("webscraper.empty")}
        </EmptyState>
      )}
      {!quick && jobs && (jobs.length > 0 || creating) && (
        <div className={jobs.length > 0 ? "scraper-box" : undefined}>
          <nav className="scraper-side" aria-label={t("webscraper.title")} hidden={jobs.length === 0}>
            <ul>
              {jobs.map((j) => (
                <li key={j.id}>
                  <Link to={`/webscraper/${j.id}`} className={j.id === id ? "current" : undefined}>
                    <span className="scraper-name">
                      {j.unseen > 0 && j.last_ok_at && <span className="scraper-dot" title={t("webscraper.list.unseen")} />}
                      {j.name}
                    </span>
                    <span className="muted scraper-sub">{subline(j)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <section className="scraper-main">
            {creating ? (
              <>
                <h2>{t("webscraper.add")}</h2>
                <Editor
                  job={null}
                  onSaved={(saved) => {
                    load();
                    navigate(`/webscraper/${saved.id}`);
                  }}
                  onCancel={() => navigate("/webscraper")}
                />
              </>
            ) : current ? (
              <JobView key={current.id} job={current} tab={params.tab ?? ""} onChanged={load} />
            ) : id && jobs ? (
              <p className="muted">{t("webscraper.notFound")}</p>
            ) : (
              <p className="muted">{t("webscraper.pick")}</p>
            )}
          </section>
        </div>
      )}
    </main>
  );
}

function subline(j: Job): string {
  if (j.running) return t("webscraper.list.running");
  if (j.paused) return t("webscraper.list.paused");
  if (j.last_error && j.last_status !== "ok") return errorLabel(j.last_error);
  if (!j.last_run_at) return t("webscraper.list.never");
  return `${t("webscraper.list.items", { n: j.items })} · ${fmt.dateTime(j.last_run_at)}`;
}

function JobView({ job, tab, onChanged }: { job: Job; tab: string; onChanged: () => void }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const base = `${API}/jobs/${job.id}`;
  const current: Tab = (TABS as readonly string[]).includes(tab) ? (tab as Tab) : "";

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const when = job.paused
    ? t("webscraper.list.paused")
    : job.interval_min && job.next_run_at
      ? `${intervalLabel(job.interval_min)}, ${t("webscraper.when.next", { at: fmt.dateTime(job.next_run_at) })}`
      : intervalLabel(job.interval_min);
  return (
    <div className="stack">
      <div>
        <h2 className="scraper-title">{job.name}</h2>
        <p className="muted scraper-urls">
          {job.urls.map((u) => {
            const link = safeUrl(u.replace("{page}", "1"));
            return (
              <span key={u}>
                {link ? (
                  <a href={link} target="_blank" rel="noopener noreferrer">
                    {u}
                  </a>
                ) : (
                  u
                )}
              </span>
            );
          })}
        </p>
        <p className="muted">
          {when}
          {job.running ? ` · ${t("webscraper.list.running")}` : job.last_run_at ? ` · ${t("webscraper.when.last", { at: fmt.dateTime(job.last_run_at) })}` : ""}
        </p>
        {job.last_error && !job.running && (
          <p className={job.last_status === "ok" ? "muted" : "field-error"} role={job.last_status === "ok" ? undefined : "alert"}>
            {errorLabel(job.last_error)}
          </p>
        )}
      </div>
      <p className="scraper-actions">
        <Button
          variant="primary"
          disabled={busy || job.running}
          busy={job.running}
          onClick={() =>
            void act(async () => {
              await api.request("POST", `${base}/run`);
              toast(t("webscraper.act.started"));
            })
          }
        >
          {t("webscraper.act.run")}
        </Button>{" "}
        <Button disabled={busy} onClick={() => void act(() => api.request("PATCH", base, { paused: !job.paused }))}>
          {job.paused ? t("webscraper.act.resume") : t("webscraper.act.pause")}
        </Button>{" "}
        <Button
          disabled={busy}
          onClick={() =>
            void act(async () => {
              const twin = await api.request<Job>("POST", `${base}/copy`);
              navigate(`/webscraper/${twin.id}/opzet`);
            })
          }
        >
          {t("webscraper.act.copy")}
        </Button>{" "}
        <Button
          variant="danger"
          disabled={busy}
          onClick={() =>
            void act(async () => {
              const ok = await confirm({ title: t("webscraper.act.remove"), message: t("webscraper.act.removeText"), confirm: t("webscraper.act.remove"), danger: true });
              if (!ok) return;
              await api.request("DELETE", base);
              navigate("/webscraper");
            })
          }
        >
          {t("webscraper.act.remove")}
        </Button>
      </p>
      <Tabs
        label={job.name}
        current={current}
        tabs={TABS.map((x) => ({ id: x, label: t(`webscraper.tabs.${TAB_LABEL[x]}`), href: x ? `/webscraper/${job.id}/${x}` : `/webscraper/${job.id}` }))}
      />
      {current === "" && <Results job={job} onChanged={onChanged} />}
      {current === "opzet" && (
        <Editor
          job={job}
          onSaved={() => {
            onChanged();
            navigate(`/webscraper/${job.id}`);
          }}
          onCancel={() => navigate(`/webscraper/${job.id}`)}
        />
      )}
      {current === "geschiedenis" && <Runs job={job} />}
      {current === "delen" && <Share job={job} />}
    </div>
  );
}

type State = "all" | "current" | "new" | "changed" | "gone";
const STATES: State[] = ["all", "current", "new", "changed", "gone"];

function Results({ job, onChanged }: { job: Job; onChanged: () => void }): JSX.Element {
  // Wat nieuw is, telt vanaf het vorige bezoek: seen_at zoals het was toen de pagina openging
  const [since] = useState(job.seen_at);
  const [state, setState] = useState<State>("all");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Item[] | null>(null);
  const [total, setTotal] = useState(0);
  const [columns, setColumns] = useState<string[]>([]);
  // Wat er in elke kolom staat (text, href, src, …): van de server, ook bij een sitemap
  const [attrs, setAttrs] = useState<Record<string, string>>({});

  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(timer);
  }, [q]);

  const load = useCallback(
    (offset: number) => {
      const p = new URLSearchParams({ state, offset: String(offset), limit: "100" });
      if (since) p.set("since", since);
      if (query) p.set("q", query);
      api.request<{ items: Item[]; total: number; columns: string[]; attrs: Record<string, string> }>("GET", `${API}/jobs/${job.id}/items?${p}`).then(
        (r) => {
          setRows((prev) => (offset ? [...(prev ?? []), ...r.items] : r.items));
          setTotal(r.total);
          setColumns(r.columns);
          setAttrs(r.attrs ?? {});
        },
        (e) => toast(errorText(e), { kind: "error" }),
      );
    },
    [job.id, state, since, query],
  );
  useEffect(() => load(0), [load, job.last_run_at]);

  useEffect(() => {
    if (job.unseen > 0) void api.request("POST", `${API}/jobs/${job.id}/seen`).then(onChanged, () => undefined);
  }, [job.id, job.unseen, onChanged]);

  async function clear() {
    const ok = await confirm({ title: t("webscraper.results.clear"), message: t("webscraper.results.clearText"), confirm: t("webscraper.results.clear"), danger: true });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/jobs/${job.id}/items`);
      onChanged();
      load(0);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const exportAs = (ext: "csv" | "xlsx" | "json") =>
    void download(`${API}/jobs/${job.id}/export.${ext}`, fileName(job.name, ext)).catch((e) => toast(errorText(e), { kind: "error" }));

  return (
    <div className="stack">
      <div className="scraper-toolbar">
        <Field label={t("webscraper.results.show")}>
          {(p) => (
            <select {...p} value={state} onChange={(e) => setState(e.target.value as State)}>
              {STATES.map((s) => (
                <option key={s} value={s}>
                  {t(`webscraper.results.${s}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("webscraper.results.search")}>{(p) => <input {...p} type="search" value={q} onChange={(e) => setQ(e.target.value)} />}</Field>
        <span className="scraper-grow" />
        <span className="muted">{t("webscraper.results.export")}</span>
        <Button variant="ghost" onClick={() => exportAs("csv")}>
          {t("webscraper.results.csv")}
        </Button>
        <Button variant="ghost" onClick={() => exportAs("xlsx")}>
          {t("webscraper.results.excel")}
        </Button>
        <Button variant="ghost" onClick={() => exportAs("json")}>
          {t("webscraper.results.json")}
        </Button>
        {job.items > 0 && (
          <Button variant="ghost" onClick={() => void clear()}>
            {t("webscraper.results.clear")}
          </Button>
        )}
      </div>
      {rows === null ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <p className="muted">{state === "all" && !query ? t("webscraper.results.none") : t("webscraper.results.noMatch")}</p>
      ) : (
        <>
          <p className="muted">{t("webscraper.results.count", { n: total })}</p>
          <div className="scraper-scroll">
            <table className="scraper-table scraper-results">
              <thead>
                <tr>
                  <th>{t("webscraper.results.found")}</th>
                  {columns.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((it) => {
                  const values = { ...it.detail, ...it.data };
                  return (
                    <tr key={it.id} className={it.gone ? "is-gone" : undefined}>
                      <td className="scraper-when">
                        {fmt.dateTime(it.first_seen)}
                        {since !== null && it.new && <span className="scraper-badge new">{t("webscraper.results.badgeNew")}</span>}
                        {it.changed_at && <span className="scraper-badge changed">{t("webscraper.results.badgeChanged")}</span>}
                        {it.gone && <span className="scraper-badge gone">{t("webscraper.results.badgeGone")}</span>}
                      </td>
                      {columns.map((c) => {
                        const before = it.prev?.[c];
                        const changed = it.prev !== null && before !== undefined && show(before) !== show(values[c]);
                        return (
                          <td
                            key={c}
                            className={changed ? "scraper-changed" : undefined}
                            title={changed ? t("webscraper.results.was", { value: show(before) }) : undefined}
                          >
                            <Cell value={values[c]} attr={attrs[c] ?? "text"} />
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {rows.length < total && (
            <p>
              <Button onClick={() => load(rows.length)}>{t("webscraper.results.more")}</Button>
            </p>
          )}
        </>
      )}
    </div>
  );
}

function Runs({ job }: { job: Job }): JSX.Element {
  const [runs, setRuns] = useState<Run[] | null>(null);
  useEffect(() => {
    api.request<{ items: Run[] }>("GET", `${API}/jobs/${job.id}/runs`).then(
      (r) => setRuns(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [job.id, job.last_run_at, job.running]);
  if (runs === null) return <Spinner />;
  if (runs.length === 0) return <p className="muted">{t("webscraper.runs.none")}</p>;
  return (
    <div className="scraper-scroll">
      <table className="scraper-table">
        <thead>
          <tr>
            <th>{t("webscraper.runs.start")}</th>
            <th>{t("webscraper.runs.duration")}</th>
            <th>{t("webscraper.runs.status")}</th>
            <th className="num">{t("webscraper.runs.pages")}</th>
            <th className="num">{t("webscraper.runs.found")}</th>
            <th className="num">{t("webscraper.runs.new")}</th>
            <th className="num">{t("webscraper.runs.changed")}</th>
            <th className="num">{t("webscraper.runs.gone")}</th>
            <th>{t("webscraper.runs.error")}</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => {
            const seconds = r.finished_at ? Math.max(0, Math.round((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000)) : null;
            return (
              <tr key={r.id}>
                <td>
                  {fmt.dateTime(r.started_at)}
                  {r.manual && <span className="muted"> ({t("webscraper.runs.manual")})</span>}
                </td>
                <td>{seconds === null ? "…" : fmt.duration(seconds)}</td>
                <td>{statusLabel(r.status)}</td>
                <td className="num">{r.pages}</td>
                <td className="num">{r.found}</td>
                <td className="num">{r.new}</td>
                <td className="num">{r.changed}</td>
                <td className="num">{r.gone}</td>
                <td>{r.error ? errorLabel(r.error) : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Share({ job }: { job: Job }): JSX.Element {
  const [key, setKey] = useState<string | null | undefined>(undefined);
  const base = `${API}/jobs/${job.id}/feed`;
  useEffect(() => {
    api.request<{ key: string | null }>("GET", base).then(
      (r) => setKey(r.key),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [base]);

  async function change(method: "POST" | "DELETE") {
    if (method === "POST" && key && !(await confirm({ title: t("webscraper.share.feedNew"), message: t("webscraper.share.feedNewText"), confirm: t("webscraper.share.feedNew") })))
      return;
    try {
      if (method === "DELETE") {
        await api.request("DELETE", base);
        setKey(null);
      } else {
        setKey((await api.request<{ key: string }>("POST", base)).key);
      }
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const feedUrl = (ext: string) => `${window.location.origin}${API}/feed/${job.id}.${ext}?key=${encodeURIComponent(key ?? "")}`;
  async function copy(text: string) {
    // Zonder klembord kan de gebruiker het adres zelf selecteren
    if (await copyText(text)) toast(t("webscraper.share.copied"));
  }

  return (
    <div className="stack scraper-share">
      <section>
        <h3>{t("webscraper.share.feed")}</h3>
        <p>{t("webscraper.share.feedIntro")}</p>
        {key === undefined ? (
          <Spinner />
        ) : key === null ? (
          <Button onClick={() => void change("POST")}>{t("webscraper.share.feedOn")}</Button>
        ) : (
          <>
            {(["xml", "json"] as const).map((ext) => (
              <p key={ext} className="scraper-feed">
                <strong>{ext === "xml" ? t("webscraper.share.rss") : t("webscraper.share.jsonFeed")}</strong>{" "}
                <code>{feedUrl(ext)}</code>{" "}
                <Button variant="ghost" onClick={() => void copy(feedUrl(ext))}>
                  {t("webscraper.share.copy")}
                </Button>
              </p>
            ))}
            <p>
              <Button onClick={() => void change("POST")}>{t("webscraper.share.feedNew")}</Button>{" "}
              <Button variant="ghost" onClick={() => void change("DELETE")}>
                {t("webscraper.share.feedOff")}
              </Button>
            </p>
          </>
        )}
      </section>
      <section>
        <h3>{t("webscraper.share.exportTitle")}</h3>
        <p>{t("webscraper.share.exportIntro")}</p>
        <p>
          {(["csv", "xlsx", "json"] as const).map((ext) => (
            <Button
              key={ext}
              onClick={() => void download(`${API}/jobs/${job.id}/export.${ext}`, fileName(job.name, ext)).catch((e) => toast(errorText(e), { kind: "error" }))}
            >
              {t(`webscraper.results.${ext === "xlsx" ? "excel" : ext}`)}
            </Button>
          ))}
        </p>
      </section>
      {job.source !== "json" && (
        <section>
          <h3>{t("webscraper.share.sitemapTitle")}</h3>
          <p>{t("webscraper.share.sitemapIntro")}</p>
          <p>
            <Button
              onClick={() => void download(`${API}/jobs/${job.id}/sitemap.json`, fileName(`${job.name}-sitemap`, "json")).catch((e) => toast(errorText(e), { kind: "error" }))}
            >
              {t("webscraper.share.sitemapExport")}
            </Button>
          </p>
        </section>
      )}
      <section>
        <h3>{t("webscraper.share.webhookTitle")}</h3>
        <p>{job.webhook ? t("webscraper.share.webhookOn", { url: job.webhook }) : t("webscraper.share.webhookOff")}</p>
      </section>
    </div>
  );
}
