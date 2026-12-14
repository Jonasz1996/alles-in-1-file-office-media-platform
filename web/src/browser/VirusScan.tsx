// Virusscan op aanvraag (plugin virusscan; rechtsklik, Virusscan): één bestand nu laten
// nakijken, of alles onder een map, een voor een met voortgang (api/app/routers/virusscan.py).
// Een eigen chunk, met de teksten van browser.
import { type JSX, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, type FileNode } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";

export interface ScanResult {
  status: "schoon" | "besmet" | "te_groot" | "fout" | "niet_gescand";
  signature: string | null;
  scanned_at: string | null;
}

export const scanStatus = (id: string) => api.request<ScanResult>("GET", `/api/v1/virusscan/files/${encodeURIComponent(id)}`);
export const scanNow = (id: string) => api.request<ScanResult>("POST", `/api/v1/virusscan/files/${encodeURIComponent(id)}`);

/** De uitslag als zin ("Schoon · 1 dec. 21:04", "Besmet: Eicar-Test-Signature"). */
export function scanText(r: ScanResult): string {
  const when = r.scanned_at ? ` · ${fmt.dateTime(r.scanned_at)}` : "";
  switch (r.status) {
    case "schoon":
      return t("browser.virus.clean") + when;
    case "besmet":
      return t("browser.virus.infected", { name: r.signature ?? "?" }) + when;
    case "te_groot":
      return t("browser.virus.tooBig") + when;
    case "fout":
      return t("browser.virus.error") + when;
    default:
      return t("browser.virus.notScanned");
  }
}

interface Hit {
  name: string;
  signature: string;
}

function Scan({ node, onClose }: { node: FileNode; onClose: () => void }): JSX.Element {
  const [done, setDone] = useState(0);
  const [total, setTotal] = useState<number | null>(null);
  const [hits, setHits] = useState<Hit[]>([]);
  const [skipped, setSkipped] = useState(0);
  const [one, setOne] = useState<ScanResult | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finished, setFinished] = useState(false);
  const stop = useRef(false);

  useEffect(() => {
    stop.current = false;
    (async () => {
      try {
        if (node.kind === "file") {
          setTotal(1);
          setOne(await scanNow(node.id));
          setDone(1);
        } else {
          const list = await api.request<{ files: { id: string; name: string }[]; more: boolean }>(
            "GET",
            `/api/v1/virusscan/folders/${encodeURIComponent(node.id)}`,
          );
          setTotal(list.files.length);
          setMore(list.more);
          for (const f of list.files) {
            if (stop.current) return;
            const r = await scanNow(f.id);
            if (r.status === "besmet") setHits((h) => [...h, { name: f.name, signature: r.signature ?? "?" }]);
            if (r.status === "te_groot" || r.status === "fout") setSkipped((n) => n + 1);
            setDone((n) => n + 1);
          }
        }
        setFinished(true);
      } catch (e) {
        setError(errorText(e));
      }
    })();
    return () => {
      stop.current = true;
    };
  }, [node]);

  return (
    <Dialog
      title={t("browser.virus.title", { name: node.name })}
      size="s"
      onClose={onClose}
      actions={
        <Button variant={finished || error ? "primary" : "default"} data-autofocus onClick={onClose}>
          {finished || error ? t("common.close") : t("common.cancel")}
        </Button>
      }
    >
      {error && <p role="alert">{error}</p>}
      {!error && !finished && (
        <p role="status">
          <Spinner inline /> {total === null ? t("browser.virus.listing") : t("browser.virus.progress", { done, total })}
        </p>
      )}
      {finished && one && <p role="status">{scanText(one)}</p>}
      {finished && !one && (
        <div role="status">
          <p>{hits.length ? t("browser.virus.foundSome", { n: hits.length }) : t("browser.virus.allClean", { n: done })}</p>
          {hits.length > 0 && (
            <ul>
              {hits.map((h) => (
                <li key={h.name}>
                  {h.name}: {h.signature}
                </li>
              ))}
            </ul>
          )}
          {skipped > 0 && <p className="muted">{t("browser.virus.skipped", { n: skipped })}</p>}
          {more && <p className="muted">{t("browser.virus.more")}</p>}
        </div>
      )}
      {(one?.status === "besmet" || hits.length > 0) && <p className="muted">{t("browser.virus.quarantine")}</p>}
    </Dialog>
  );
}

/** Opent de scan van dit bestand of deze map. */
export function openVirusScan(node: FileNode): void {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<Scan node={node} onClose={close} />);
}
