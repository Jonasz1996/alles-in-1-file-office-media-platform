// /netwerk/snelheid (plugin netwerk-snelheid, docs/netwerk.md): een snelheidstest naar de server,
// zoals OpenSpeedTest. Ping en jitter met kleine verzoeken na elkaar, daarna een paar downloads en
// uploads tegelijk, elk een vaste tijd lang. De bytes zijn willekeurig (niet te comprimeren).

import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Wrap } from "./Wrap";
import { toast } from "../ui/toast";
import "./netwerk.css";

const BASE = "/api/v1/netwerk/snelheid";
const SECONDS = 8;
const STREAMS = 4;
const UPLOAD_CHUNK = 4 * 1024 * 1024;

type Phase = "idle" | "ping" | "download" | "upload" | "done";

interface Result {
  id: string;
  at: string;
  target: string;
  download: number;
  upload: number;
  ping: number;
  jitter: number;
  label?: string;
  device?: string;
  ip?: string;
}

interface Live {
  ping: number | null;
  jitter: number | null;
  download: number | null;
  upload: number | null;
}

const EMPTY: Live = { ping: null, jitter: null, download: null, upload: null };

function mbps(bytes: number, ms: number): number {
  return ms > 0 ? (bytes * 8) / (ms / 1000) / 1e6 : 0;
}

function fixed(n: number | null | undefined, digits = 1): string {
  return n == null ? "—" : n.toFixed(n >= 100 ? 0 : digits);
}

/** Ping: 12 lege verzoeken na elkaar; de mediaan, jitter = gemiddeld verschil tussen opvolgers. */
async function measurePing(signal: AbortSignal): Promise<{ ping: number; jitter: number }> {
  const times: number[] = [];
  for (let i = 0; i < 12; i++) {
    const t0 = performance.now();
    await api.rawRequest(`${BASE}/ping?r=${Math.random()}`, { cache: "no-store", signal });
    times.push(performance.now() - t0);
  }
  const rest = times.slice(2); // de eerste twee warmen de verbinding op
  const sorted = [...rest].sort((a, b) => a - b);
  const ping = sorted[Math.floor(sorted.length / 2)];
  let diff = 0;
  for (let i = 1; i < rest.length; i++) diff += Math.abs(rest[i] - rest[i - 1]);
  return { ping, jitter: diff / Math.max(1, rest.length - 1) };
}

/** Download: STREAMS lussen tegelijk, SECONDS lang; tussendoor het huidige tempo melden. */
async function measureDownload(signal: AbortSignal, onRate: (v: number) => void): Promise<number> {
  const stop = new AbortController();
  signal.addEventListener("abort", () => stop.abort());
  let bytes = 0;
  const t0 = performance.now();
  const timer = setInterval(() => onRate(mbps(bytes, performance.now() - t0)), 250);
  const end = setTimeout(() => stop.abort(), SECONDS * 1000);
  async function loop() {
    while (!stop.signal.aborted) {
      const res = await api.rawRequest(`${BASE}/download?mb=50&r=${Math.random()}`, { cache: "no-store", signal: stop.signal });
      const reader = res.body?.getReader();
      if (!reader) return;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        bytes += value.byteLength;
      }
    }
  }
  await Promise.allSettled(Array.from({ length: STREAMS }, loop));
  clearInterval(timer);
  clearTimeout(end);
  if (signal.aborted) throw new DOMException("aborted", "AbortError");
  return mbps(bytes, performance.now() - t0);
}

function randomChunk(): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(UPLOAD_CHUNK);
  for (let i = 0; i < out.length; i += 65536) crypto.getRandomValues(out.subarray(i, i + 65536));
  return out;
}

/** Upload: STREAMS lussen die elk blokken van 4 MB sturen; telt wat klaar is binnen de tijd. */
async function measureUpload(signal: AbortSignal, onRate: (v: number) => void): Promise<number> {
  const chunk = randomChunk();
  const stop = new AbortController();
  signal.addEventListener("abort", () => stop.abort());
  let bytes = 0;
  const t0 = performance.now();
  const timer = setInterval(() => onRate(mbps(bytes, performance.now() - t0)), 250);
  const end = setTimeout(() => stop.abort(), SECONDS * 1000);
  async function loop() {
    while (!stop.signal.aborted) {
      await api.rawRequest(`${BASE}/upload`, {
        method: "POST",
        body: chunk,
        headers: { "Content-Type": "application/octet-stream" },
        signal: stop.signal,
      });
      bytes += chunk.byteLength;
    }
  }
  await Promise.allSettled(Array.from({ length: STREAMS }, loop));
  clearInterval(timer);
  clearTimeout(end);
  if (signal.aborted) throw new DOMException("aborted", "AbortError");
  return mbps(bytes, performance.now() - t0);
}

function Gauge({ label, value, unit, active }: { label: string; value: number | null; unit: string; active: boolean }): JSX.Element {
  return (
    <div className={`net-gauge${active ? " active" : ""}`}>
      <span className="net-gauge-label">{label}</span>
      <span className="net-gauge-value">{fixed(value)}</span>
      <span className="net-gauge-unit">{unit}</span>
    </div>
  );
}

/** embedded: als deel van de pagina Netwerk (NetwerkPage), met een kop i.p.v. een paginatitel. */
export default function SnelheidPage({ embedded = false }: { embedded?: boolean }): JSX.Element {
  const [phase, setPhase] = useState<Phase>("idle");
  const [live, setLive] = useState<Live>(EMPTY);
  const [label, setLabel] = useState("");
  const [history, setHistory] = useState<Result[] | null>(null);
  const abort = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    api.request<{ items: Result[] }>("GET", `${BASE}/resultaten`).then(
      (r) => setHistory(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);
  useEffect(() => () => abort.current?.abort(), []);

  async function run() {
    const ctl = new AbortController();
    abort.current = ctl;
    setLive(EMPTY);
    try {
      setPhase("ping");
      const p = await measurePing(ctl.signal);
      setLive((l) => ({ ...l, ...p }));
      setPhase("download");
      const download = await measureDownload(ctl.signal, (v) => setLive((l) => ({ ...l, download: v })));
      setLive((l) => ({ ...l, download }));
      setPhase("upload");
      const upload = await measureUpload(ctl.signal, (v) => setLive((l) => ({ ...l, upload: v })));
      setLive((l) => ({ ...l, upload }));
      setPhase("done");
      const round = (n: number) => Math.round(n * 100) / 100;
      await api.request("POST", `${BASE}/resultaten`, {
        download: round(download),
        upload: round(upload),
        ping: round(p.ping),
        jitter: round(p.jitter),
        label: label.trim(),
      });
      toast(t("netwerk.speed.saved"));
      load();
    } catch (e) {
      if (ctl.signal.aborted) {
        setPhase("idle");
        return;
      }
      setPhase("idle");
      toast(`${t("netwerk.speed.failed")}: ${errorText(e)}`, { kind: "error" });
    } finally {
      abort.current = null;
    }
  }

  async function remove(r: Result) {
    const ok = await confirm({ title: t("netwerk.speed.remove"), message: new Date(r.at).toLocaleString(), confirm: t("netwerk.speed.remove"), danger: true });
    if (!ok) return;
    await api.request("DELETE", `${BASE}/resultaten/${r.id}`).then(load, (e) => toast(errorText(e), { kind: "error" }));
  }

  const busy = phase === "ping" || phase === "download" || phase === "upload";
  const best = history?.length ? Math.max(...history.map((r) => r.download)) : null;
  return (
    <Wrap embedded={embedded} title={t("netwerk.speed.title")}>
      <p className="muted">{t("netwerk.speed.intro")}</p>
      <section className="net-speed">
        <div className="net-gauges">
          <Gauge label={t("netwerk.speed.ping")} value={live.ping} unit={t("netwerk.speed.ms")} active={phase === "ping"} />
          <Gauge label={t("netwerk.speed.jitter")} value={live.jitter} unit={t("netwerk.speed.ms")} active={phase === "ping"} />
          <Gauge label={t("netwerk.speed.download")} value={live.download} unit={t("netwerk.speed.mbps")} active={phase === "download"} />
          <Gauge label={t("netwerk.speed.upload")} value={live.upload} unit={t("netwerk.speed.mbps")} active={phase === "upload"} />
        </div>
        <p className="net-phase" aria-live="polite">
          {phase !== "idle" ? t(`netwerk.speed.phase.${phase}`) : " "}
        </p>
        <div className="net-row">
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder={t("netwerk.speed.label")} aria-label={t("netwerk.speed.label")} maxLength={100} disabled={busy} />
          {busy ? (
            <Button onClick={() => abort.current?.abort()}>{t("netwerk.speed.stop")}</Button>
          ) : (
            <Button variant="primary" onClick={() => void run()}>
              {phase === "done" ? t("netwerk.speed.again") : t("netwerk.speed.start")}
            </Button>
          )}
        </div>
      </section>
      <section>
        <h2>{t("netwerk.speed.history")}</h2>
        {best != null && <p className="muted">{t("netwerk.speed.best", { value: fixed(best) })}</p>}
        {history && history.length === 0 && <p className="muted">{t("netwerk.speed.none")}</p>}
        {history && history.length > 0 && (
          <div className="net-table-wrap">
            <table className="net-table">
              <thead>
                <tr>
                  <th>{t("netwerk.speed.when")}</th>
                  <th>{t("netwerk.speed.download")}</th>
                  <th>{t("netwerk.speed.upload")}</th>
                  <th>{t("netwerk.speed.ping")}</th>
                  <th>{t("netwerk.speed.jitter")}</th>
                  <th>{t("netwerk.speed.device")}</th>
                  <th>{t("netwerk.speed.ip")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {history.map((r) => (
                  <tr key={r.id}>
                    <td>{new Date(r.at).toLocaleString()}</td>
                    <td>{fixed(r.download)}</td>
                    <td>{fixed(r.upload)}</td>
                    <td>{fixed(r.ping)}</td>
                    <td>{fixed(r.jitter)}</td>
                    <td>{r.label || r.device || "—"}</td>
                    <td>{r.ip || "—"}</td>
                    <td>
                      <Button onClick={() => void remove(r)}>{t("netwerk.speed.remove")}</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </Wrap>
  );
}
