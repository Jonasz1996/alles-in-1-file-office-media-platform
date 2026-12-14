// /netwerk/sitecheck (plugin netwerk-sitecheck, docs/netwerk.md): een website van buitenaf nakijken,
// zoals Web-Check. De server doet alle checks (app/netwerk/sitecheck.py); deze pagina toont het
// verslag per onderdeel, met een score en wat er ontbreekt. Elk verslag wordt bewaard.

import { type FormEvent, type JSX, type ReactNode, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Wrap } from "./Wrap";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./netwerk.css";

const BASE = "/api/v1/netwerk/sitecheck";

interface Part {
  ok: boolean;
  ms: number;
  data?: unknown;
  error?: string;
}

interface Report {
  id: string;
  url: string;
  host: string;
  at: string;
  ms: number | null;
  score?: { value: number; notes: string[] };
  [section: string]: unknown;
}

interface HistoryItem {
  id: string;
  at: string;
  target: string;
  url?: string;
  score?: number | null;
}

const ORDER = ["http", "redirect_https", "tls", "headers", "dns", "ip", "domain", "page", "files", "ports"] as const;

function scalar(v: unknown): string {
  if (v === null || v === undefined || v === "") return t("netwerk.site.empty");
  if (v === true) return t("netwerk.site.yes");
  if (v === false) return t("netwerk.site.no");
  return String(v);
}

/** Een waarde als leesbare boom: objecten als tabel, lijsten als opsomming. */
function Value({ value, depth = 0 }: { value: unknown; depth?: number }): JSX.Element {
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">{t("netwerk.site.empty")}</span>;
    if (value.every((v) => typeof v !== "object" || v === null)) return <span>{value.map(scalar).join(", ")}</span>;
    return (
      <ul className="net-list">
        {value.map((v, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: vaste lijst uit het verslag
          <li key={i}>
            <Value value={v} depth={depth + 1} />
          </li>
        ))}
      </ul>
    );
  }
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return <span className="muted">{t("netwerk.site.empty")}</span>;
    return (
      <table className={`net-kv depth-${Math.min(depth, 2)}`}>
        <tbody>
          {entries.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>
                <Value value={v} depth={depth + 1} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return <span className="net-scalar">{scalar(value)}</span>;
}

function Ports({ data }: { data: { port: number; open: boolean }[] }): JSX.Element {
  return (
    <div className="net-ports">
      {data.map((p) => (
        <span key={p.port} className={`net-port${p.open ? " open" : ""}`}>
          {p.port} {p.open ? t("netwerk.site.open") : t("netwerk.site.closed")}
        </span>
      ))}
    </div>
  );
}

function Section({ id, part }: { id: string; part: unknown }): JSX.Element | null {
  if (part == null) return null;
  const p = part as Part;
  let body: ReactNode;
  if (!p.ok) body = <p className="net-bad">{t("netwerk.site.failed", { error: p.error ?? "?" })}</p>;
  else if (id === "ports" && Array.isArray(p.data)) body = <Ports data={p.data as { port: number; open: boolean }[]} />;
  else body = <Value value={p.data} />;
  return (
    <details className="net-section" open={id !== "page" && id !== "files"}>
      <summary>
        <span className={p.ok ? "net-ok" : "net-bad"} aria-hidden="true">
          {p.ok ? "●" : "○"}
        </span>{" "}
        {t(`netwerk.site.sections.${id}` as MessageKey)}
        {p.ms ? <span className="muted"> · {t("netwerk.site.took", { ms: p.ms })}</span> : null}
      </summary>
      {body}
    </details>
  );
}

function ReportView({ report }: { report: Report }): JSX.Element {
  const s = report.score;
  const tone = !s ? "" : s.value >= 80 ? "good" : s.value >= 50 ? "mid" : "bad";
  return (
    <article className="net-report">
      <header className="net-report-head">
        {s && (
          <div className={`net-score ${tone}`} title={t("netwerk.site.score")}>
            {s.value}
          </div>
        )}
        <div>
          <h2>{report.host}</h2>
          <p className="muted">
            <a href={report.url} target="_blank" rel="noreferrer noopener">
              {report.url}
            </a>{" "}
            · {new Date(report.at).toLocaleString()}
            {report.ms != null && <> · {t("netwerk.site.took", { ms: report.ms })}</>}
          </p>
          {s && s.notes.length > 0 && (
            <ul className="net-notes">
              {s.notes.map((n) => (
                <li key={n}>{t(`netwerk.site.notes.${n}` as MessageKey)}</li>
              ))}
            </ul>
          )}
        </div>
      </header>
      {ORDER.map((id) => (
        <Section key={id} id={id} part={report[id]} />
      ))}
    </article>
  );
}

/** embedded: als deel van de pagina Netwerk (NetwerkPage), met een kop i.p.v. een paginatitel. */
export default function SitecheckPage({ embedded = false }: { embedded?: boolean }): JSX.Element {
  const [url, setUrl] = useState("");
  const [ports, setPorts] = useState(true);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [history, setHistory] = useState<HistoryItem[] | null>(null);

  const load = useCallback(() => {
    api.request<{ items: HistoryItem[] }>("GET", BASE).then(
      (r) => setHistory(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!url.trim() || busy) return;
    setBusy(true);
    setReport(null);
    try {
      setReport(await api.request<Report>("POST", BASE, { url: url.trim(), ports }));
      load();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function open(id: string) {
    await api.request<Report>("GET", `${BASE}/${id}`).then(setReport, (e) => toast(errorText(e), { kind: "error" }));
  }

  async function remove(h: HistoryItem) {
    const ok = await confirm({ title: t("netwerk.site.remove"), message: h.target, confirm: t("netwerk.site.remove"), danger: true });
    if (!ok) return;
    await api.request("DELETE", `${BASE}/${h.id}`).then(
      () => {
        if (report?.id === h.id) setReport(null);
        load();
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }

  return (
    <Wrap embedded={embedded} title={t("netwerk.site.title")}>
      <p className="muted">{t("netwerk.site.intro")}</p>
      <form className="net-row" onSubmit={(e) => void submit(e)}>
        <input type="text" inputMode="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={t("netwerk.site.url")} aria-label={t("netwerk.site.url")} disabled={busy} />
        <label className="net-check">
          <input type="checkbox" checked={ports} onChange={(e) => setPorts(e.target.checked)} disabled={busy} /> {t("netwerk.site.ports")}
        </label>
        <Button type="submit" variant="primary" busy={busy}>
          {t("netwerk.site.run")}
        </Button>
      </form>
      <div className="net-site">
        <div className="net-site-main">
          {busy && (
            <p className="muted">
              <Spinner /> {t("netwerk.site.running")}
            </p>
          )}
          {report && <ReportView report={report} />}
        </div>
        <aside className="net-site-history">
          <h2>{t("netwerk.site.history")}</h2>
          {history && history.length === 0 && <p className="muted">{t("netwerk.site.none")}</p>}
          <ul>
            {history?.map((h) => (
              <li key={h.id} className={report?.id === h.id ? "current" : undefined}>
                <button type="button" className="net-link" onClick={() => void open(h.id)}>
                  <strong>{h.target}</strong>
                  <span className="muted">
                    {new Date(h.at).toLocaleString()}
                    {h.score != null && ` · ${h.score}`}
                  </span>
                </button>
                <Button variant="ghost" onClick={() => void remove(h)} aria-label={t("netwerk.site.remove")}>
                  ×
                </Button>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </Wrap>
  );
}
