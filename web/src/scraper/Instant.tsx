// Snel scrapen (plugin webscraper, docs/webscraper.md), zoals Instant Data Scraper en Web Data
// Harvester: een adres (of de bladwijzer op de pagina zelf, of een bewaarde pagina) → de server
// herkent de lijsten en tabellen → kolommen hernoemen of weghalen → de volgende pagina's afgaan
// → CSV, Excel, JSON of kopiëren, of bewaren als opdracht die elke dag opnieuw kijkt.
// Wat je aan het doen bent, blijft in dit tabblad bewaard (sessionStorage): zo kan de
// bladwijzer pagina na pagina toevoegen, ook als hij dit venster opnieuw laadt.

import { type ChangeEvent, type FormEvent, type JSX, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { API, copyText, download, errorLabel, fileName, type Job, safeUrl, saveBlob, shortUrl, type Values } from "./api";
import { Cell } from "./Cell";
import {
  addRows,
  bookmarklet,
  type Col,
  colsOf,
  delayMs,
  fieldsOf,
  HELLO,
  hostOf,
  type IncomingPage,
  type InstantResult,
  type InstantTable,
  incoming,
  JOB_MAX_PAGES,
  MAX_HTML,
  MAX_PAGES,
  MAX_ROWS,
  matrix,
  type NextLink,
  pageUrlIn,
  READY,
  rowKey,
  SHOWN,
  specOf,
  toCsv,
  toJson,
  toTsv,
  visible,
} from "./instant";

/** Wat er nu op het scherm staat (en in sessionStorage). */
interface Session {
  url: string;
  kind: "html" | "json";
  title: string;
  /** De HTML kwam uit je browser (de bladwijzer of een bestand), niet van de server */
  fromBrowser: boolean;
  tables: InstantTable[];
  pick: number;
  item: string;
  cols: Col[];
  rows: Values[];
  pages: number;
  candidates: NextLink[];
  /** "" geen volgende pagina, "0".."n" een voorstel, "own" een eigen selector */
  next: string;
  nextSelector: string;
  nextUrl: string | null;
  visited: string[];
}

const STORE = "webscraper-snel";
const STORE_MAX = 4_000_000;
const NO_FILE_URL = "https://bestand.invalid/";

function persist(s: Session | null): void {
  try {
    const raw = s ? JSON.stringify(s) : "";
    if (raw && raw.length < STORE_MAX) sessionStorage.setItem(STORE, raw);
    else sessionStorage.removeItem(STORE);
  } catch {
    /* vol of uitgeschakeld: dan niet bewaren */
  }
}

function restore(): Session | null {
  try {
    const raw = sessionStorage.getItem(STORE);
    if (!raw) return null;
    const s = JSON.parse(raw) as Session;
    return typeof s.url === "string" && Array.isArray(s.cols) && Array.isArray(s.rows) && Array.isArray(s.visited) ? s : null;
  } catch {
    return null;
  }
}

function sessionOf(r: InstantResult, fromBrowser: boolean): Session {
  const i = r.next ? r.next_candidates.findIndex((c) => c.url === r.next?.url && c.selector === r.next?.selector) : -1;
  const candidates = r.next && i < 0 ? [r.next, ...r.next_candidates] : r.next_candidates;
  return {
    url: r.url,
    kind: r.kind,
    title: r.title,
    fromBrowser,
    tables: r.tables,
    pick: r.pick,
    item: r.item,
    cols: colsOf(r.columns),
    rows: r.rows.slice(0, MAX_ROWS),
    pages: 1,
    candidates,
    next: r.next ? String(Math.max(0, i)) : "",
    nextSelector: r.next?.selector ?? "",
    nextUrl: r.next?.url ?? null,
    visited: [r.url],
  };
}

/** Wachten, maar meteen stoppen als stop.current aangaat. */
function wait(ms: number, stop: { current: boolean }): Promise<void> {
  const until = Date.now() + ms;
  return new Promise((resolve) => {
    const tick = () => (stop.current || Date.now() >= until ? resolve() : setTimeout(tick, Math.min(200, Math.max(0, until - Date.now()))));
    tick();
  });
}

export function Instant({ onSaved }: { onSaved: (job: Job) => void }): JSX.Element {
  const [s, setS] = useState<Session | null>(restore);
  const [url, setUrl] = useState(() => (s && s.url !== NO_FILE_URL ? s.url : ""));
  const [headers, setHeaders] = useState("");
  const [busy, setBusy] = useState(false);
  const [crawling, setCrawling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [ownItem, setOwnItem] = useState("");
  const [ownNext, setOwnNext] = useState("");
  const [maxPages, setMaxPages] = useState(20);
  const [minDelay, setMinDelay] = useState(1);
  const [maxDelay, setMaxDelay] = useState(3);
  const [dedupe, setDedupe] = useState(true);
  const [pending, setPending] = useState<IncomingPage | null>(null);
  const [waiting, setWaiting] = useState(() => new URLSearchParams(window.location.search).get("van") === "bladwijzer");
  const [slow, setSlow] = useState(false);
  const stop = useRef(false);
  /** De HTML van de pagina als die uit je browser kwam (te groot voor sessionStorage) */
  const html = useRef<string | null>(null);
  const mark = useRef<HTMLAnchorElement>(null);
  const file = useRef<HTMLInputElement>(null);

  const named = useMemo(() => (s ? visible(s.cols) : []), [s]);
  const base = s ? s.title || hostOf(s.url) : "webscraper";
  const hidden = s ? s.cols.filter((c) => c.hidden).length : 0;

  // De bladwijzer: React laat geen javascript:-link toe in href, dus zo
  useEffect(() => {
    mark.current?.setAttribute("href", bookmarklet(window.location.origin));
  }, []);

  // Stoppen met afgaan als de pagina weggaat
  useEffect(
    () => () => {
      stop.current = true;
    },
    [],
  );

  // Bewaren in dit tabblad: even na een wijziging (niet tijdens het afgaan), en meteen als de
  // pagina weggaat of herlaadt (de bladwijzer laadt dit venster opnieuw)
  const latest = useRef(s);
  latest.current = s;
  useEffect(() => {
    if (crawling) return;
    const timer = setTimeout(() => persist(s), 400);
    return () => clearTimeout(timer);
  }, [s, crawling]);
  useEffect(() => {
    const flush = () => persist(latest.current);
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, []);

  // Geen pagina binnen na een paar seconden: uitleggen wat je dan kunt doen
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(timer);
  }, [waiting]);

  // De bladwijzer: "hallo" beantwoorden, dan komt de pagina
  const receive = useRef<(page: IncomingPage) => void>(() => undefined);
  receive.current = (page: IncomingPage) => {
    setWaiting(false);
    if (waiting) window.history.replaceState(window.history.state, "", window.location.pathname);
    if (page.html.length > MAX_HTML) {
      setError(t("webscraper.instant.tooBig"));
      return;
    }
    if (waiting && !s?.cols.length && !busy && !crawling) void detect({ page });
    else setPending(page);
  };
  useEffect(() => {
    function onMessage(e: MessageEvent) {
      const data: unknown = e.data;
      if (typeof data === "object" && data !== null && (data as { type?: unknown }).type === HELLO && e.source && "postMessage" in e.source) {
        try {
          (e.source as Window).postMessage({ type: READY }, e.origin);
        } catch {
          /* een pagina zonder eigen adres (origin "null"): die kan de pagina niet sturen */
        }
        return;
      }
      const page = incoming(data);
      if (page) receive.current(page);
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  async function post(body: Record<string, unknown>): Promise<InstantResult> {
    return api.request<InstantResult>("POST", `${API}/instant`, { headers: headers.trim() || undefined, ...body });
  }

  /** Herkennen: een nieuw adres, een pagina uit je browser, een andere tabel of een eigen selector. */
  async function detect(o: { fresh?: boolean; page?: IncomingPage; pick?: number; item?: string }) {
    let target: string;
    if (o.page) {
      target = o.page.url;
      html.current = o.page.html;
    } else if (o.fresh || !s) {
      target = url.trim();
      html.current = null;
    } else {
      if (s.fromBrowser && html.current === null) {
        setError(t("webscraper.instant.gone"));
        return;
      }
      target = s.url;
    }
    if (!target) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    setPending(null);
    try {
      const r = await post({ url: target, html: html.current ?? undefined, pick: o.pick ?? 0, item: o.item ?? "" });
      const fromBrowser = html.current !== null;
      if (r.error) {
        setError(errorLabel(r.error));
        // Een eigen selector die niets vindt: laten staan wat er was
        if (o.item && s) return;
        setS(r.error === "no_table" ? { ...sessionOf(r, fromBrowser), cols: [], rows: [] } : null);
        return;
      }
      setS(sessionOf(r, fromBrowser));
      if (o.page && !url.trim()) setUrl(o.page.url);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    stop.current = true;
    void detect({ fresh: true });
  }

  async function openFile(e: ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0];
    e.target.value = "";
    if (!picked) return;
    if (picked.size > MAX_HTML) {
      setError(t("webscraper.instant.tooBig"));
      return;
    }
    const text = await picked.text();
    const typed = url.trim();
    const pageUrl = /^https?:\/\/\S+$/i.test(typed) ? typed : (pageUrlIn(text) ?? NO_FILE_URL);
    void detect({ page: { url: pageUrl, title: picked.name, html: text } });
  }

  function update(patch: Partial<Session>) {
    setS((prev) => (prev ? { ...prev, ...patch } : prev));
  }

  function setCol(index: number, patch: Partial<Col>) {
    setS((prev) => (prev ? { ...prev, cols: prev.cols.map((c, i) => (i === index ? { ...c, ...patch } : c)) } : prev));
  }

  function chooseNext(value: string) {
    if (!s) return;
    setNotice(null);
    if (value === "") update({ next: "", nextSelector: "", nextUrl: null });
    else if (value === "own") update({ next: "own", nextSelector: ownNext.trim(), nextUrl: null });
    else {
      const c = s.candidates[Number(value)];
      if (c) update({ next: value, nextSelector: c.selector, nextUrl: c.url });
    }
  }

  async function testNext() {
    const selector = ownNext.trim();
    if (!s || !selector) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await post({ url: s.url, html: html.current ?? undefined, item: s.item, columns: specOf(s.cols), next: selector });
      update({ next: "own", nextSelector: selector, nextUrl: r.next?.url ?? null });
      if (r.error) setError(errorLabel(r.error));
      else if (!r.next) setNotice(t("webscraper.instant.nextMissing"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  /** De volgende pagina's afgaan, zoals Instant Data Scraper: met de opzet van de eerste pagina. */
  async function crawl() {
    if (!s?.nextUrl) return;
    const cols = s.cols;
    const seen = new Set(s.rows.map((row) => rowKey(row, cols)));
    const visited = new Set(s.visited);
    let next: string | null = s.nextUrl;
    let pages = s.pages;
    let count = s.rows.length;
    let reason: string | null = null;
    stop.current = false;
    setCrawling(true);
    setError(null);
    setNotice(null);
    try {
      while (next && !stop.current) {
        if (pages >= maxPages) {
          reason = t("webscraper.instant.stopPages", { n: pages });
          break;
        }
        if (count >= MAX_ROWS) {
          reason = t("webscraper.instant.stopRows", { n: MAX_ROWS });
          break;
        }
        if (visited.has(next)) {
          reason = t("webscraper.instant.stopLoop");
          break;
        }
        await wait(delayMs(minDelay, maxDelay), stop);
        if (stop.current) break;
        const target: string = next;
        visited.add(target);
        const r = await post({ url: target, item: s.item, columns: specOf(cols), next: s.nextSelector });
        if (r.error) {
          setError(`${errorLabel(r.error)} (${shortUrl(target, 80)})`);
          break;
        }
        const fresh = addRows(seen, r.rows, cols, dedupe).slice(0, MAX_ROWS - count);
        count += fresh.length;
        pages += 1;
        next = r.next?.url ?? null;
        const nextUrl = next;
        const done = [...visited];
        setS((prev) => (prev ? { ...prev, rows: [...prev.rows, ...fresh], pages: prev.pages + 1, nextUrl, visited: done } : prev));
        if (dedupe && r.rows.length > 0 && fresh.length === 0) {
          reason = t("webscraper.instant.stopSame");
          break;
        }
      }
      if (!reason && !next) reason = t("webscraper.instant.done", { n: pages });
      if (!reason && stop.current) reason = t("webscraper.instant.stopped");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setCrawling(false);
    }
    if (reason) setNotice(reason);
  }

  /** Een pagina uit je browser bij de rijen voegen (met dezelfde kolommen). */
  async function append(page: IncomingPage) {
    if (!s) return;
    setPending(null);
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await post({ url: page.url, html: page.html, item: s.item, columns: specOf(s.cols), next: s.nextSelector });
      if (r.error) {
        setError(errorLabel(r.error));
        return;
      }
      const seen = new Set(s.rows.map((row) => rowKey(row, s.cols)));
      const fresh = addRows(seen, r.rows, s.cols, dedupe).slice(0, Math.max(0, MAX_ROWS - s.rows.length));
      const nextUrl = r.next?.url ?? null;
      setS((prev) => (prev ? { ...prev, rows: [...prev.rows, ...fresh], pages: prev.pages + 1, nextUrl, visited: [...prev.visited, page.url] } : prev));
      toast(t("webscraper.instant.appended", { n: fresh.length }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function exportText(ext: "csv" | "json") {
    if (!s) return;
    const text = ext === "csv" ? toCsv(named, s.rows) : toJson(named, s.rows);
    saveBlob(new Blob([text], { type: ext === "csv" ? "text/csv;charset=utf-8" : "application/json" }), fileName(base, ext));
  }

  async function exportXlsx() {
    if (!s) return;
    try {
      await download(`${API}/xlsx`, fileName(base, "xlsx"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: base.slice(0, 200), columns: named.map((c) => c.name), rows: matrix(named, s.rows) }),
      });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function copy() {
    if (!s) return;
    if (await copyText(toTsv(named, s.rows))) toast(t("webscraper.instant.copied", { n: s.rows.length }));
    else toast(t("webscraper.instant.copyFailed"), { kind: "error" });
  }

  async function saveJob() {
    if (!s || named.length === 0) return;
    setBusy(true);
    try {
      const job = await api.request<Job>("POST", `${API}/jobs`, {
        name: base.slice(0, 200),
        urls: [s.url],
        source: s.kind,
        headers: headers.trim() || undefined,
        item: s.item,
        fields: fieldsOf(named),
        next: s.next ? s.nextSelector : "",
        max_pages: s.next ? Math.min(JOB_MAX_PAGES, Math.max(1, maxPages)) : 1,
        interval_min: 1440,
        notify: "new",
      });
      await api.request("POST", `${API}/jobs/${job.id}/run`);
      toast(t("webscraper.instant.saved"));
      onSaved(job);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    stop.current = true;
    html.current = null;
    setS(null);
    setError(null);
    setNotice(null);
    setPending(null);
  }

  const working = busy || crawling;
  return (
    <div className="stack scraper-instant">
      <p>{t("webscraper.instant.intro")}</p>
      <form className="scraper-toolbar" onSubmit={submit}>
        <span className="scraper-grow">
          <Field label={t("webscraper.instant.url")}>
            {(p) => (
              <input {...p} type="url" required value={url} placeholder={t("webscraper.setup.urlPlaceholder")} onChange={(e) => setUrl(e.target.value)} />
            )}
          </Field>
        </span>
        <Button type="submit" variant="primary" busy={busy} disabled={crawling}>
          {t("webscraper.instant.go")}
        </Button>
      </form>
      <details className="scraper-details">
        <summary>{t("webscraper.instant.more")}</summary>
        <div className="stack">
          <section>
            <h3>{t("webscraper.instant.markTitle")}</h3>
            <p>{t("webscraper.instant.markIntro")}</p>
            <p>
              <a
                ref={mark}
                className="btn scraper-mark"
                href="#snel-scrapen"
                onClick={(e) => {
                  e.preventDefault();
                  toast(t("webscraper.instant.markDrag"));
                }}
              >
                {t("webscraper.instant.mark")}
              </a>
            </p>
            <small className="muted">{t("webscraper.instant.markHint")}</small>
          </section>
          <section>
            <h3>{t("webscraper.instant.fileTitle")}</h3>
            <p>{t("webscraper.instant.fileIntro")}</p>
            <Button onClick={() => file.current?.click()} disabled={working}>
              {t("webscraper.instant.file")}
            </Button>
            <input ref={file} type="file" accept=".html,.htm,.xhtml,.json,text/html,application/json" hidden onChange={(e) => void openFile(e)} />
          </section>
          <Field label={t("webscraper.setup.headers")} hint={t("webscraper.instant.headersHint")}>
            {(p) => <textarea {...p} rows={2} value={headers} onChange={(e) => setHeaders(e.target.value)} />}
          </Field>
        </div>
      </details>

      {waiting && (
        <p className="muted" role="status">
          {slow ? t("webscraper.instant.waitSlow") : t("webscraper.instant.waiting")}
        </p>
      )}
      {pending && (
        <div className="scraper-incoming" role="status">
          <p>{t("webscraper.instant.incoming", { host: hostOf(pending.url) })}</p>
          <p className="scraper-actions">
            {s && s.cols.length > 0 && (
              <Button variant="primary" onClick={() => void append(pending)} disabled={working}>
                {t("webscraper.instant.append")}
              </Button>
            )}
            <Button onClick={() => void detect({ page: pending })} disabled={working}>
              {t("webscraper.instant.restart")}
            </Button>
            <Button variant="ghost" onClick={() => setPending(null)}>
              {t("webscraper.instant.ignore")}
            </Button>
          </p>
        </div>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}

      {s && (
        <section className="stack" aria-label={t("webscraper.instant.result")}>
          <div>
            <h3 className="scraper-title">{s.title || hostOf(s.url)}</h3>
            <p className="muted scraper-urls">
              <span>
                {safeUrl(s.url) && s.url !== NO_FILE_URL ? (
                  <a href={s.url} target="_blank" rel="noopener noreferrer">
                    {shortUrl(s.url, 90)}
                  </a>
                ) : (
                  t("webscraper.instant.fromFile")
                )}
                {s.fromBrowser && ` · ${t("webscraper.instant.fromBrowser")}`}
              </span>
            </p>
          </div>

          {s.tables.length > 0 && (
            <div className="scraper-toolbar">
              <Field label={t("webscraper.instant.table")}>
                {(p) => (
                  <select {...p} value={String(s.pick)} disabled={working} onChange={(e) => void detect({ pick: Number(e.target.value) })}>
                    {s.pick < 0 && <option value="-1">{t("webscraper.instant.ownOption", { selector: s.item })}</option>}
                    {s.tables.map((tb, i) => (
                      <option key={`${i}-${tb.selector}`} value={String(i)}>
                        {t(tb.kind === "table" ? "webscraper.instant.tableOption" : "webscraper.instant.listOption", {
                          n: i + 1,
                          count: tb.count,
                          sample: tb.sample.length > 60 ? `${tb.sample.slice(0, 59)}…` : tb.sample,
                        })}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Button onClick={() => void detect({ pick: s.pick < 0 ? 0 : (s.pick + 1) % s.tables.length })} disabled={working || (s.tables.length < 2 && s.pick >= 0)}>
                {t("webscraper.instant.another")}
              </Button>
            </div>
          )}
          <details className="scraper-details">
            <summary>{t("webscraper.instant.ownTitle")}</summary>
            <form
              className="scraper-toolbar"
              onSubmit={(e) => {
                e.preventDefault();
                if (ownItem.trim()) void detect({ item: ownItem.trim() });
              }}
            >
              <span className="scraper-grow">
                <Field label={t("webscraper.instant.ownItem")} hint={s.kind === "json" ? t("webscraper.setup.itemHintJson") : t("webscraper.instant.ownItemHint")}>
                  {(p) => <input {...p} value={ownItem} onChange={(e) => setOwnItem(e.target.value)} />}
                </Field>
              </span>
              <Button type="submit" disabled={working || !ownItem.trim()}>
                {t("webscraper.instant.useOwn")}
              </Button>
            </form>
          </details>

          {s.cols.length > 0 && (
            <>
              <p className="muted" role="status">
                {t("webscraper.instant.rows", { n: s.rows.length })} · {t("webscraper.instant.pages", { n: s.pages })}
                {hidden > 0 && (
                  <>
                    {" · "}
                    <Button variant="link" onClick={() => update({ cols: s.cols.map((c) => ({ ...c, hidden: false })) })}>
                      {t("webscraper.instant.restore", { n: hidden })}
                    </Button>
                  </>
                )}
              </p>
              <div className="scraper-scroll">
                <table className="scraper-table scraper-results scraper-instant-table">
                  <thead>
                    <tr>
                      {s.cols.map((c, i) =>
                        c.hidden ? null : (
                          <th key={c.key}>
                            <span className="scraper-colhead">
                              <input
                                value={c.label}
                                aria-label={t("webscraper.instant.column", { n: i + 1 })}
                                onChange={(e) => setCol(i, { label: e.target.value })}
                              />
                              <IconButton icon="close" label={t("webscraper.instant.removeColumn", { name: c.label || c.key })} onClick={() => setCol(i, { hidden: true })} />
                            </span>
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {s.rows.slice(0, SHOWN).map((row, r) => (
                      // biome-ignore lint/suspicious/noArrayIndexKey: rijen hebben geen eigen sleutel en veranderen niet van plaats
                      <tr key={r}>
                        {s.cols.map((c) =>
                          c.hidden ? null : (
                            <td key={c.key}>
                              <Cell value={row[c.key]} attr={c.attr} />
                            </td>
                          ),
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {s.rows.length > SHOWN && <p className="muted">{t("webscraper.instant.shown", { n: SHOWN })}</p>}

              <fieldset className="scraper-fieldset scraper-next">
                <legend>{t("webscraper.instant.nextTitle")}</legend>
                <div className="scraper-toolbar">
                  <Field label={t("webscraper.instant.nextLink")}>
                    {(p) => (
                      <select {...p} value={s.next} disabled={working || s.pages > 1} onChange={(e) => chooseNext(e.target.value)}>
                        <option value="">{t("webscraper.instant.nextNone")}</option>
                        {s.candidates.map((c, i) => (
                          <option key={`${i}-${c.url}`} value={String(i)}>
                            {c.text ? `${c.text.slice(0, 40)} · ${shortUrl(c.url, 60)}` : shortUrl(c.url, 80)}
                          </option>
                        ))}
                        <option value="own">{t("webscraper.instant.nextOwn")}</option>
                      </select>
                    )}
                  </Field>
                  {s.next === "own" && s.pages === 1 && (
                    <>
                      <Field label={t("webscraper.instant.nextSelector")} hint={s.kind === "json" ? t("webscraper.setup.nextHintJson") : t("webscraper.setup.nextHint")}>
                        {(p) => <input {...p} value={ownNext} onChange={(e) => setOwnNext(e.target.value)} />}
                      </Field>
                      <Button onClick={() => void testNext()} disabled={working || !ownNext.trim()}>
                        {t("webscraper.instant.nextTest")}
                      </Button>
                    </>
                  )}
                </div>
                {(s.nextUrl || s.pages === 1) && (
                  <p className="muted">{s.nextUrl ? t("webscraper.instant.nextUrl", { url: shortUrl(s.nextUrl, 90) }) : t("webscraper.instant.nextNoUrl")}</p>
                )}
                {(s.nextUrl || crawling) && (
                  <div className="scraper-toolbar">
                    <Field label={t("webscraper.instant.maxPages")}>
                      {(p) => (
                        <input
                          {...p}
                          type="number"
                          min={2}
                          max={MAX_PAGES}
                          value={maxPages}
                          disabled={crawling}
                          onChange={(e) => setMaxPages(Math.min(MAX_PAGES, Math.max(1, Number(e.target.value) || 1)))}
                        />
                      )}
                    </Field>
                    <Field label={t("webscraper.instant.minDelay")}>
                      {(p) => (
                        <input
                          {...p}
                          type="number"
                          min={0}
                          max={60}
                          step={0.5}
                          value={minDelay}
                          disabled={crawling}
                          onChange={(e) => setMinDelay(Math.min(60, Math.max(0, Number(e.target.value) || 0)))}
                        />
                      )}
                    </Field>
                    <Field label={t("webscraper.instant.maxDelay")}>
                      {(p) => (
                        <input
                          {...p}
                          type="number"
                          min={0}
                          max={120}
                          step={0.5}
                          value={maxDelay}
                          disabled={crawling}
                          onChange={(e) => setMaxDelay(Math.min(120, Math.max(0, Number(e.target.value) || 0)))}
                        />
                      )}
                    </Field>
                    <label className="scraper-checkbox">
                      <input type="checkbox" checked={dedupe} disabled={crawling} onChange={(e) => setDedupe(e.target.checked)} />
                      {t("webscraper.instant.dedupe")}
                    </label>
                    {crawling ? (
                      <Button
                        variant="danger"
                        onClick={() => {
                          stop.current = true;
                        }}
                      >
                        {t("webscraper.instant.stop")}
                      </Button>
                    ) : (
                      <Button variant="primary" onClick={() => void crawl()} disabled={busy}>
                        {t("webscraper.instant.crawl")}
                      </Button>
                    )}
                  </div>
                )}
                {crawling && <p role="status">{t("webscraper.instant.crawling", { n: s.pages + 1 })}</p>}
                {notice && (
                  <p className="muted" role="status">
                    {notice}
                  </p>
                )}
              </fieldset>

              <div className="scraper-toolbar scraper-exports">
                <span className="muted">{t("webscraper.results.export")}</span>
                <Button variant="ghost" onClick={() => exportText("csv")}>
                  {t("webscraper.results.csv")}
                </Button>
                <Button variant="ghost" onClick={() => void exportXlsx()}>
                  {t("webscraper.results.excel")}
                </Button>
                <Button variant="ghost" onClick={() => exportText("json")}>
                  {t("webscraper.results.json")}
                </Button>
                <Button variant="ghost" icon="copy" onClick={() => void copy()}>
                  {t("webscraper.instant.copy")}
                </Button>
                <span className="scraper-grow" />
                <Button onClick={() => void saveJob()} disabled={working || named.length === 0}>
                  {t("webscraper.instant.save")}
                </Button>
                <Button variant="ghost" onClick={reset} disabled={busy}>
                  {t("webscraper.instant.reset")}
                </Button>
              </div>
              <small className="muted">{s.fromBrowser ? t("webscraper.instant.saveHintBrowser") : t("webscraper.instant.saveHint")}</small>
            </>
          )}
          {s.cols.length === 0 && (
            <p>
              <Button variant="ghost" onClick={reset}>
                {t("webscraper.instant.reset")}
              </Button>
            </p>
          )}
        </section>
      )}
    </div>
  );
}
