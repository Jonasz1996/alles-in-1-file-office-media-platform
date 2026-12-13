// /o/<token> (plugin overdracht, docs/overdracht.md): een overdracht downloaden, of bestanden
// sturen met een ontvangstlink. Zonder in te loggen: alleen de publieke routes van de plugin
// (/api/v1/overdracht/publiek/...), met een sleutel die de server bij het openen geeft.

import { type DragEvent, type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, errorFromBody } from "../api";
import { errorText, fmt, t } from "../i18n";
import { markReady } from "../perf";
import { type RouteProps, usePath } from "../router";
import { Button } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { API, type PublicInfo, TUS, type TransferFile, tusClient, tusMeta, uploadAll } from "./common";
import { decryptStream, importKey, keyFromHash, type Manifest, openManifest, plainSize } from "./e2e";
import "./overdracht.css";

const PUB = `${API}/publiek`;

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(path, { ...init, credentials: "omit" });
  } catch {
    throw new ApiError(0, "Geen verbinding", "network");
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      /* geen JSON */
    }
    throw errorFromBody(res.status, body);
  }
  return res;
}

class Session {
  key: string | null = null;
  password: string | undefined;
  constructor(readonly token: string) {}

  async open(password?: string): Promise<PublicInfo> {
    const res = await call(`${PUB}/open`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(password === undefined ? { token: this.token } : { token: this.token, password }),
    });
    const body = (await res.json()) as { key: string; info: PublicInfo };
    this.key = body.key;
    if (password !== undefined) this.password = password;
    return body.info;
  }

  refresh = async (): Promise<boolean> => {
    try {
      await this.open(this.password);
      return true;
    } catch {
      return false;
    }
  };

  raw = (url: string, init: RequestInit = {}) => {
    const headers = new Headers(init.headers);
    if (this.key) headers.set("Authorization", `Bearer ${this.key}`);
    return call(url, { ...init, headers });
  };

  info = async () => (await (await this.raw(`${PUB}/info`)).json()) as PublicInfo;

  url(path: string): string {
    return `${path}?${new URLSearchParams({ key: this.key ?? "" })}`;
  }
}

type Problem = "gone" | "expired" | "used_up" | "password" | "full" | "not_yet" | "ip" | null;

function problemOf(e: unknown): Problem {
  if (!(e instanceof ApiError)) return null;
  if (e.code === "password_required" || e.code === "wrong_password") return "password";
  if (e.code === "transfer_used_up") return "used_up";
  if (e.code === "transfer_expired") return "expired";
  if (e.code === "transfer_full") return "full";
  if (e.code === "transfer_not_yet") return "not_yet";
  if (e.code === "transfer_ip") return "ip";
  if (e.status === 404) return "gone";
  return null;
}

export default function PublicTransferPage(_: RouteProps): JSX.Element {
  const token = /^\/o\/([A-Za-z0-9_-]+)\/?$/.exec(usePath())?.[1] ?? null;
  return <PublicTransfer key={token ?? ""} token={token} />;
}

function PublicTransfer({ token }: { token: string | null }): JSX.Element {
  const session = useMemo(() => (token ? new Session(token) : null), [token]);
  const [info, setInfo] = useState<PublicInfo | null>(null);
  const [problem, setProblem] = useState<Problem>(token ? null : "gone");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");

  const open = useCallback(
    async (pw?: string) => {
      if (!session) return;
      setBusy(true);
      try {
        setInfo(await session.open(pw));
        setProblem(null);
        setError(null);
      } catch (e) {
        const p = problemOf(e);
        setProblem(p);
        if (p === "password" && pw !== undefined) setError(errorText(e));
        else if (!p) setError(errorText(e));
      } finally {
        setBusy(false);
        markReady("overdracht");
      }
    },
    [session],
  );
  useEffect(() => {
    void open();
  }, [open]);

  const refresh = useCallback(() => {
    session?.info().then(setInfo, (e) => setProblem(problemOf(e) ?? "gone"));
  }, [session]);

  function submit(e: FormEvent) {
    e.preventDefault();
    void open(password);
  }

  return (
    <main className="overdracht-public">
      <h1>{info?.title ?? t("overdracht.public.title")}</h1>
      {busy && !info && <Spinner />}
      {problem === "gone" && <p role="alert">{t("overdracht.public.gone")}</p>}
      {problem === "expired" && <p role="alert">{t("overdracht.public.expired")}</p>}
      {problem === "used_up" && <p role="alert">{t("overdracht.public.usedUp")}</p>}
      {problem === "full" && <p role="alert">{t("overdracht.public.full")}</p>}
      {problem === "not_yet" && <p role="alert">{t("overdracht.public.notYet")}</p>}
      {problem === "ip" && <p role="alert">{t("overdracht.public.ip")}</p>}
      {problem === "password" && (
        <form className="stack" onSubmit={submit}>
          <p>{t("overdracht.public.passwordAsk")}</p>
          <label>
            {t("overdracht.public.password")}{" "}
            <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
          </label>
          {error && <p className="field-error" role="alert">{error}</p>}
          <p>
            <Button type="submit" variant="primary" busy={busy}>
              {t("overdracht.public.open")}
            </Button>
          </p>
        </form>
      )}
      {!problem && error && <p role="alert">{error}</p>}
      {info && !problem && session && (
        <>
          <p className="muted">
            {info.owner_name && t("overdracht.public.from", { name: info.owner_name })}
            {info.recipient && ` · ${t("overdracht.public.forYou", { name: info.recipient })}`}
            {info.expires_at && ` · ${t("overdracht.public.expires", { when: fmt.dateTime(info.expires_at) })}`}
            {info.downloads_left != null && ` · ${t("overdracht.public.left", { n: info.downloads_left })}`}
          </p>
          {info.message && <p className="overdracht-message">{info.message}</p>}
          {info.kind === "send" ? (
            <Downloads info={info} session={session} onChange={refresh} />
          ) : (
            <Receive info={info} session={session} onChange={refresh} onProblem={setProblem} />
          )}
        </>
      )}
    </main>
  );
}

function Downloads({ info, session, onChange }: { info: PublicInfo; session: Session; onChange: () => void }): JSX.Element {
  // Na een download het aantal dat over is bijwerken (de download zelf loopt in de browser)
  const later = () => setTimeout(onChange, 1500);
  if (info.e2e) return <SecureDownloads info={info} session={session} onChange={onChange} />;
  if (!info.files.length) return <p className="muted">{t("overdracht.public.empty")}</p>;
  return (
    <>
      <p>
        <a className="btn primary" href={session.url(`${PUB}/zip`)} download="" onClick={later}>
          {t("overdracht.public.downloadAll", { size: fmt.bytes(info.total_bytes) })}
        </a>
      </p>
      <table className="table">
        <tbody>
          {info.files.map((f) => (
            <tr key={f.id}>
              <td>{f.path}</td>
              <td>{fmt.bytes(f.size)}</td>
              <td>
                <a href={session.url(`${PUB}/bestand/${f.id}`)} download="" onClick={later}>
                  {t("overdracht.public.download")}
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

type SaveTarget = { write: (part: Uint8Array) => Promise<void>; close: () => Promise<void> };

/** Waar de klare bytes heen gaan: een bestand op schijf (Chromium) of een Blob in het geheugen. */
async function saveTarget(name: string, type: string): Promise<SaveTarget> {
  const picker = (window as unknown as { showSaveFilePicker?: (o: { suggestedName: string }) => Promise<FileSystemFileHandle> })
    .showSaveFilePicker;
  if (picker) {
    try {
      const handle = await picker({ suggestedName: name });
      const writable = await handle.createWritable();
      return { write: (p) => writable.write(p as Uint8Array<ArrayBuffer>), close: () => writable.close() };
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") throw e;
      /* geen toestemming: dan in het geheugen */
    }
  }
  const parts: Uint8Array[] = [];
  return {
    write: async (p) => {
      parts.push(p);
    },
    close: async () => {
      const url = URL.createObjectURL(new Blob(parts as BlobPart[], { type: type || "application/octet-stream" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
  };
}

/** Eind-tot-eind: de sleutel uit het #-deel, namen en inhoud in de browser ontsleutelen. */
function SecureDownloads({ info, session, onChange }: { info: PublicInfo; session: Session; onChange: () => void }): JSX.Element {
  const keyText = useMemo(() => keyFromHash(window.location.hash), []);
  const [key, setKey] = useState<CryptoKey | null>(null);
  const [names, setNames] = useState<Manifest>({});
  const [error, setError] = useState<string | null>(keyText ? null : t("overdracht.public.noKey"));
  const [busy, setBusy] = useState<{ id: string; fraction: number } | null>(null);

  useEffect(() => {
    if (!keyText) return;
    let alive = true;
    importKey(keyText)
      .then(async (k) => {
        const m = await openManifest(k, info.e2e_meta);
        if (alive) {
          setKey(k);
          setNames(m);
        }
      })
      .catch(() => alive && setError(t("overdracht.public.badKey")));
    return () => {
      alive = false;
    };
  }, [keyText, info.e2e_meta]);

  const entry = (f: TransferFile) => names[f.path.split("/").pop() ?? ""];

  async function download(f: TransferFile) {
    if (!key || busy) return;
    const meta = entry(f);
    const name = (meta?.path ?? f.path).split("/").pop() ?? "bestand";
    setError(null);
    try {
      const target = await saveTarget(name, meta?.type ?? "");
      setBusy({ id: f.id, fraction: 0 });
      const res = await session.raw(`${PUB}/bestand/${f.id}`);
      if (!res.body) throw new Error(t("overdracht.public.badFile"));
      await decryptStream(key, res.body, f.size, target.write, (fraction) => setBusy({ id: f.id, fraction }));
      await target.close();
      onChange();
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) {
        setError(e instanceof ApiError ? errorText(e) : t("overdracht.public.badFile"));
      }
    } finally {
      setBusy(null);
    }
  }

  if (!info.files.length) return <p className="muted">{t("overdracht.public.empty")}</p>;
  return (
    <>
      <p className="muted">{t("overdracht.public.e2e")}</p>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <table className="table">
        <tbody>
          {info.files.map((f) => {
            const meta = entry(f);
            return (
              <tr key={f.id}>
                <td>{meta?.path ?? t("overdracht.public.lockedName")}</td>
                <td>{fmt.bytes(meta?.size ?? plainSize(f.size))}</td>
                <td>
                  {busy?.id === f.id ? (
                    <progress max={1} value={busy.fraction} />
                  ) : (
                    <button type="button" className="link" disabled={!key || !!busy} onClick={() => void download(f)}>
                      {t("overdracht.public.download")}
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

function Receive({
  info,
  session,
  onChange,
  onProblem,
}: {
  info: PublicInfo;
  session: Session;
  onChange: () => void;
  onProblem: (p: Problem) => void;
}): JSX.Element {
  const client = useMemo(
    () =>
      tusClient({
        token: () => session.key,
        refresh: session.refresh,
        create: (name, size, meta) =>
          session.raw(`${PUB}/tus`, {
            method: "POST",
            headers: { ...TUS, "Upload-Length": String(size), "Upload-Metadata": tusMeta({ ...meta, filename: name }) },
          }),
        raw: session.raw,
      }),
    [session],
  );
  const [over, setOver] = useState(false);
  const [progress, setProgress] = useState<{ name: string; fraction: number } | null>(null);
  const [sent, setSent] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const running = useRef(false);

  async function send(list: FileList | null) {
    if (!list?.length || running.current) return;
    running.current = true;
    setError(null);
    const files = Array.from(list);
    try {
      await uploadAll(client, files, (name, fraction) => setProgress({ name, fraction }), session.token);
      setSent((s) => [...s, ...files.map((f) => f.name)]);
      setProgress(null);
      onChange();
    } catch (e) {
      const p = problemOf(e);
      if (p === "full") setError(t("overdracht.public.full"));
      else if (p) onProblem(p);
      else setError(errorText(e));
    } finally {
      running.current = false;
    }
  }

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void send(e.dataTransfer.files);
  };
  const limits =
    info.files_left != null && info.bytes_left != null
      ? t("overdracht.public.limits", { files: info.files_left, size: fmt.bytes(info.bytes_left) })
      : info.files_left != null
        ? t("overdracht.public.filesLeft", { n: info.files_left })
        : info.bytes_left != null
          ? t("overdracht.public.bytesLeft", { size: fmt.bytes(info.bytes_left) })
          : null;
  return (
    <>
      <h2>{t("overdracht.public.sendTitle", { name: info.owner_name })}</h2>
      {limits && <p className="muted">{limits}</p>}
      <div
        className={`overdracht-drop${over ? " over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <p className="muted">{t("overdracht.public.sendHint")}</p>
        <label className="btn primary">
          {t("overdracht.pickFiles")}
          <input type="file" multiple hidden onChange={(e) => void send(e.target.files)} />
        </label>
      </div>
      {progress && (
        <div className="overdracht-progress" role="status">
          <progress max={1} value={progress.fraction} /> {Math.round(progress.fraction * 100)}%{" "}
          {progress.name && <span className="muted">{t("overdracht.uploading", { name: progress.name })}</span>}
        </div>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
      {sent.length > 0 && (
        <>
          <h3>{t("overdracht.public.sent")}</h3>
          <ul>
            {sent.map((n, i) => (
              <li key={`${n}-${i}`}>{n}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
