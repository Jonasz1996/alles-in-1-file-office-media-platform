// Opslag per bestand (plugin blobinfo, api/app/blobinfo.py): welke blobs een bestand (met zijn
// eerdere versies) of een map gebruikt, hoe groot, waar en met hoeveel kopieën. Een eigen chunk
// met een eigen woordenboek (blobinfo); rechtsklik "Opslag" in Bestanden.
import { type CSSProperties, type JSX, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import { errorText, fmt, loadAreas, t } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import "./blobinfo.css";

export interface BlobRow {
  sha256: string;
  size: number;
  role: "current" | "version" | "file";
  created_at: string | null;
  files: number;
  refs: number | null;
  place: string;
  copies: number | null;
  nas: boolean;
  target: number | null;
}

export interface BlobInfo {
  kind: string;
  split: boolean;
  default_copies: number | null;
  blobs: BlobRow[];
  totals: {
    files: number;
    logical: number;
    unique: number;
    stored: number | null;
  };
  more: boolean;
}

/** Een vaste kleur per inhoud (uit de hash): dezelfde blob is overal dezelfde kleur. */
export function hue(sha: string): number {
  return Number.parseInt(sha.slice(0, 6), 16) % 360;
}

/** Wat er in de kolom Kopieën staat. */
export function copiesText(
  b: Pick<BlobRow, "copies" | "target" | "nas" | "place">,
): string {
  if (!b.place) return t("blobinfo.missing");
  if (b.nas) return t("blobinfo.onNas");
  if (b.copies === null) return t("blobinfo.unknown");
  const now = t("blobinfo.copies", { n: b.copies });
  return b.target && b.target !== b.copies ? `${now} → ${t("blobinfo.copies", { n: b.target })}` : now;
}

function roleText(b: BlobRow): string {
  if (b.role === "current") return t("blobinfo.current");
  if (b.role === "version")
    return b.created_at
      ? t("blobinfo.versionOf", { date: fmt.dateTime(b.created_at) })
      : t("blobinfo.version");
  return t("blobinfo.files", { n: b.files });
}

function BlobTable({ info }: { info: BlobInfo }): JSX.Element {
  const tot = info.totals;
  const admin = info.blobs.some((b) => b.refs !== null);
  return (
    <div className="stack">
      <p className="blobinfo-totals">
        {t("blobinfo.totals", {
          n: tot.files,
          logical: fmt.bytes(tot.logical),
          unique: fmt.bytes(tot.unique),
        })}
        {tot.stored !== null && (
          <> · {t("blobinfo.stored", { stored: fmt.bytes(tot.stored) })}</>
        )}
      </p>
      {!info.split && <p className="muted">{t("blobinfo.noSplit")}</p>}
      {info.blobs.length === 0 ? (
        <p className="muted">{t("blobinfo.none")}</p>
      ) : (
        <div className="table-wrap">
          <table className="blobinfo-table">
            <thead>
              <tr>
                <th>{t("blobinfo.blob")}</th>
                <th>{t("blobinfo.role")}</th>
                <th className="num">{t("blobinfo.size")}</th>
                <th>{t("blobinfo.copiesHead")}</th>
                <th className="wide-only">{t("blobinfo.place")}</th>
                {admin && (
                  <th className="wide-only num">{t("blobinfo.refs")}</th>
                )}
              </tr>
            </thead>
            <tbody>
              {info.blobs.map((b, i) => (
                <tr key={`${b.sha256}-${i}`} data-blob={b.sha256}>
                  <td>
                    <span
                      className="blob-chip"
                      style={{ "--blob-hue": hue(b.sha256) } as CSSProperties}
                      title={b.sha256}
                    >
                      <code>{b.sha256.slice(0, 10)}</code>
                    </span>
                  </td>
                  <td>{roleText(b)}</td>
                  <td className="num">{fmt.bytes(b.size)}</td>
                  <td>{copiesText(b)}</td>
                  <td className="wide-only">
                    <code>{b.place || "—"}</code>
                  </td>
                  {admin && <td className="wide-only num">{b.refs ?? ""}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {info.more && <p className="muted">{t("blobinfo.more")}</p>}
      <p className="muted">{t("blobinfo.explain")}</p>
    </div>
  );
}

function BlobInfoDialog({
  node,
  onClose,
}: {
  node: { id: string; name: string };
  onClose(): void;
}): JSX.Element {
  const [info, setInfo] = useState<BlobInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api
      .request<BlobInfo>(
        "GET",
        `/api/v1/blobinfo/${encodeURIComponent(node.id)}`,
      )
      .then(
        (r) => live && setInfo(r),
        (e) => live && setError(errorText(e)),
      );
    return () => {
      live = false;
    };
  }, [node.id]);

  return (
    <Dialog
      title={t("blobinfo.title", { name: node.name })}
      size="m"
      onClose={onClose}
    >
      {!info && !error && <Spinner />}
      {info && <BlobTable info={info} />}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

/** Opent Opslag voor dit bestand of deze map (laadt eerst de teksten). */
export async function openBlobInfo(node: {
  id: string;
  name: string;
}): Promise<void> {
  await loadAreas(["blobinfo"]);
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
  root.render(<BlobInfoDialog node={node} onClose={close} />);
}
