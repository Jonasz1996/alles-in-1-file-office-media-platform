// /overdracht (plugin overdracht, docs/overdracht.md): de Gokapi- en WeTransfer-vervanger.
// Overzicht van je overdrachten, een nieuwe maken (bestanden versturen of een ontvangstlink) en
// per overdracht de link, de instellingen, de bestanden en het log van elke download.
// Een eigen chunk: alleen als de plugin aan staat (menu-item), anders nooit geladen.

import {
  type ClipboardEvent,
  type DragEvent,
  type FormEvent,
  type JSX,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { DEFAULT_STYLE, toSvg } from "../qr/render";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { absolute, API, copy, type Transfer, TUS, tusClient, tusMeta, uploadAll, uploadEncrypted } from "./common";
import { importKey, type Manifest, newKey, openManifest, rememberKey, sealManifest, storedKey } from "./e2e";
import { qrRows } from "./qrcode";
import "./overdracht.css";

const EXPIRY_DAYS = [1, 3, 7, 14, 30, 90];

function sendClient(id: string) {
  return tusClient({
    token: () => api.accessToken,
    refresh: () => api.refresh(),
    create: (name, size, meta) =>
      api.rawRequest(`${API}/${id}/tus`, {
        method: "POST",
        headers: { ...TUS, "Upload-Length": String(size), "Upload-Metadata": tusMeta({ ...meta, filename: name }) },
      }),
    raw: (url, init) => api.rawRequest(url, init),
  });
}

export default function OverdrachtPage({ params }: RouteProps): JSX.Element {
  const id = params.id;
  return id ? <Detail key={id} id={id} /> : <Overview />;
}

function stateLabel(x: Transfer): string {
  return t(`overdracht.state.${x.state}`);
}

function Overview(): JSX.Element {
  const user = useCurrentUser();
  const [items, setItems] = useState<Transfer[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [form, setForm] = useState<"send" | "receive" | null>(null);

  const reload = useCallback(() => {
    api.request<Transfer[]>("GET", `${API}${all ? "?alle=1" : ""}`).then(setItems, (e) => setError(errorText(e)));
  }, [all]);
  useEffect(reload, [reload]);
  useReloadOn((e) => e.type === "overdracht", reload, 500);

  return (
    <main className="wide overdracht">
      <PageTitle>{t("overdracht.title")}</PageTitle>
      <p className="muted">{t("overdracht.intro")}</p>
      <p className="row">
        <Button variant="primary" icon="upload" onClick={() => setForm("send")}>
          {t("overdracht.newSend")}
        </Button>{" "}
        <Button icon="download" onClick={() => setForm("receive")}>
          {t("overdracht.newReceive")}
        </Button>
        {user?.role === "admin" && (
          <label className="overdracht-all">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> {t("overdracht.all")}
          </label>
        )}
      </p>
      {form && <NewForm kind={form} onCancel={() => setForm(null)} />}
      <details className="overdracht-curl">
        <summary>{t("overdracht.curlTitle")}</summary>
        <p className="muted">{t("overdracht.curlText")}</p>
        <pre>{`curl -u ${user?.email ?? "e-mail"}:<app-wachtwoord> -T foto.jpg ${absolute(`${API}/curl/`)}\ncurl -u ${user?.email ?? "e-mail"}:<app-wachtwoord> -H "Max-Downloads: 1" -H "Max-Days: 7" -T map.zip ${absolute(`${API}/curl/`)}`}</pre>
        <p>
          <Link to="/account">{t("overdracht.curlAppPassword")}</Link>
        </p>
      </details>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <Spinner />}
      {items?.length === 0 && !form && (
        <EmptyState icon="share" title={t("overdracht.none")}>
          <p>{t("overdracht.noneText")}</p>
        </EmptyState>
      )}
      {items && items.length > 0 && (
        <table className="table">
          <caption className="sr-only">{t("overdracht.list")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("overdracht.colTitle")}</th>
              <th scope="col">{t("overdracht.colKind")}</th>
              {all && <th scope="col">{t("overdracht.colOwner")}</th>}
              <th scope="col">{t("overdracht.colFiles")}</th>
              <th scope="col">{t("overdracht.colDownloads")}</th>
              <th scope="col">{t("overdracht.colExpires")}</th>
              <th scope="col">{t("overdracht.colState")}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((x) => (
              <tr key={x.id} className={x.state === "open" ? undefined : "muted"}>
                <td>
                  <Link to={`/overdracht/${x.id}`}>{x.title}</Link>
                </td>
                <td>{t(`overdracht.kind.${x.kind}`)}</td>
                {all && <td>{x.owner_name ?? ""}</td>}
                <td>{t("overdracht.filesCount", { n: x.file_count, size: fmt.bytes(x.total_bytes) })}</td>
                <td>
                  {x.kind === "send"
                    ? x.max_downloads
                      ? t("overdracht.downloadsOf", { n: x.downloads, max: x.max_downloads })
                      : x.downloads
                    : ""}
                </td>
                <td>{x.expires_at ? fmt.dateTime(x.expires_at) : t("overdracht.never")}</td>
                <td>{stateLabel(x)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}

function numberOrNull(v: string): number | null {
  const n = Number(v);
  return v.trim() && Number.isFinite(n) && n > 0 ? Math.floor(n) : null;
}

function expiryFrom(days: string): string | null {
  return days === "0" ? null : new Date(Date.now() + Number(days) * 86_400_000).toISOString();
}

/** De laatste keuzes van het formulier, per browser (zoals de standaardwaarden van Gokapi). */
interface Defaults {
  maxDownloads: string;
  days: string;
  deleteFiles: boolean;
  notifyMe: boolean;
  e2e: boolean;
}
const DEFAULTS_KEY = "overdracht-standaard";
function loadDefaults(): Defaults {
  const base: Defaults = { maxDownloads: "", days: "7", deleteFiles: true, notifyMe: false, e2e: false };
  try {
    return { ...base, ...(JSON.parse(localStorage.getItem(DEFAULTS_KEY) ?? "{}") as Partial<Defaults>) };
  } catch {
    return base;
  }
}
function saveDefaults(d: Defaults): void {
  try {
    localStorage.setItem(DEFAULTS_KEY, JSON.stringify(d));
  } catch {
    /* opslag uit */
  }
}

/** Plakken (Ctrl+V): bestanden of een afbeelding uit het klembord, of tekst als tekst.txt. */
function pasted(e: ClipboardEvent): File[] {
  const data = e.clipboardData;
  const files = Array.from(data.files ?? []);
  if (files.length) return files;
  const text = data.getData("text/plain");
  const target = e.target as HTMLElement;
  if (!text || target.closest("input, textarea")) return [];
  return [new File([text], t("overdracht.pastedName"), { type: "text/plain", lastModified: Date.now() })];
}

/** Een ISO-tijd uit <input type="datetime-local"> (lokale tijd), of null. */
function fromLocalInput(v: string): string | null {
  return v ? new Date(v).toISOString() : null;
}

/** Bestanden kiezen of slepen (ook een hele map). */
function FilePicker({ files, onFiles }: { files: File[]; onFiles: (f: File[]) => void }): JSX.Element {
  const folderInput = useRef<HTMLInputElement | null>(null);
  const [over, setOver] = useState(false);
  useEffect(() => {
    // webkitdirectory staat niet in de React-typen; als attribuut werkt het overal
    folderInput.current?.setAttribute("webkitdirectory", "");
  }, []);
  const add = (list: FileList | null) => list && onFiles([...files, ...Array.from(list)]);
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    add(e.dataTransfer.files);
  };
  const total = files.reduce((n, f) => n + f.size, 0);
  return (
    <div
      className={`overdracht-drop${over ? " over" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
    >
      <p className="muted">{t("overdracht.formFilesHint")}</p>
      <p className="muted">{t("overdracht.pasteHint")}</p>
      <p className="row">
        <label className="btn">
          {t("overdracht.pickFiles")}
          <input type="file" multiple hidden onChange={(e) => add(e.target.files)} />
        </label>{" "}
        <label className="btn">
          {t("overdracht.pickFolder")}
          <input ref={folderInput} type="file" multiple hidden onChange={(e) => add(e.target.files)} />
        </label>
      </p>
      {files.length > 0 && (
        <p>
          {t("overdracht.filesCount", { n: files.length, size: fmt.bytes(total) })}{" "}
          <button type="button" className="link" onClick={() => onFiles([])}>
            {t("overdracht.cancel")}
          </button>
        </p>
      )}
    </div>
  );
}

function Progress({ name, fraction }: { name: string; fraction: number }): JSX.Element {
  return (
    <div className="overdracht-progress" role="status">
      <progress max={1} value={fraction} /> {Math.round(fraction * 100)}%{" "}
      {name && <span className="muted">{t("overdracht.uploading", { name })}</span>}
    </div>
  );
}

function NewForm({ kind, onCancel }: { kind: "send" | "receive"; onCancel: () => void }): JSX.Element {
  const defaults = useMemo(loadDefaults, []);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [maxDownloads, setMaxDownloads] = useState(defaults.maxDownloads);
  const [maxFiles, setMaxFiles] = useState("");
  const [maxGb, setMaxGb] = useState("");
  const [days, setDays] = useState(defaults.days);
  const [password, setPassword] = useState("");
  const [deleteFiles, setDeleteFiles] = useState(defaults.deleteFiles);
  const [notifyMe, setNotifyMe] = useState(defaults.notifyMe);
  const [e2e, setE2e] = useState(kind === "send" && defaults.e2e);
  const [ips, setIps] = useState("");
  const [from, setFrom] = useState("");
  const [rate, setRate] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ name: string; fraction: number } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (kind === "send" && !files.length) {
      setError(t("overdracht.noFiles"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const gb = Number(maxGb.replace(",", "."));
      const secure = kind === "send" && e2e;
      const created = await api.request<Transfer>("POST", API, {
        kind,
        title: title.trim() || (secure ? "" : files[0]?.name) || t("overdracht.title"),
        message,
        password: password || null,
        expires_at: expiryFrom(days),
        max_downloads: kind === "send" ? numberOrNull(maxDownloads) : null,
        max_files: kind === "receive" ? numberOrNull(maxFiles) : null,
        max_bytes: kind === "receive" && maxGb.trim() && gb > 0 ? Math.floor(gb * 1024 ** 3) : null,
        delete_files: deleteFiles,
        notify: notifyMe,
        e2e: secure,
        allowed_ips: ips,
        available_from: fromLocalInput(from),
        rate_kbps: numberOrNull(rate),
      });
      saveDefaults({ maxDownloads, days, deleteFiles, notifyMe, e2e: secure });
      if (secure) {
        const { key, text } = await newKey();
        rememberKey(created.id, text);
        const manifest = await uploadEncrypted(sendClient(created.id), files, key, (name, fraction) => setProgress({ name, fraction }), created.id);
        await api.request("PATCH", `${API}/${created.id}`, { e2e_meta: await sealManifest(key, manifest) });
      } else if (kind === "send") {
        await uploadAll(sendClient(created.id), files, (name, fraction) => setProgress({ name, fraction }), created.id);
      }
      navigate(`/overdracht/${created.id}`);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <form
      className="stack overdracht-form"
      onSubmit={submit}
      onPaste={(e) => {
        if (kind !== "send") return;
        const got = pasted(e);
        if (got.length) {
          e.preventDefault();
          setFiles((f) => [...f, ...got]);
        }
      }}
    >
      <h2>{kind === "send" ? t("overdracht.newSend") : t("overdracht.newReceive")}</h2>
      {kind === "send" && <FilePicker files={files} onFiles={setFiles} />}
      <Field label={t("overdracht.formTitle")}>
        {(p) => <input {...p} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />}
      </Field>
      <Field label={t("overdracht.formMessage")}>
        {(p) => <textarea {...p} rows={3} value={message} onChange={(e) => setMessage(e.target.value)} />}
      </Field>
      {kind === "send" ? (
        <Field label={t("overdracht.maxDownloads")} hint={t("overdracht.maxDownloadsHint")}>
          {(p) => <input {...p} type="number" min={1} value={maxDownloads} onChange={(e) => setMaxDownloads(e.target.value)} />}
        </Field>
      ) : (
        <>
          <Field label={t("overdracht.maxFiles")} hint={t("overdracht.limitHint")}>
            {(p) => <input {...p} type="number" min={1} value={maxFiles} onChange={(e) => setMaxFiles(e.target.value)} />}
          </Field>
          <Field label={t("overdracht.maxGb")} hint={t("overdracht.limitHint")}>
            {(p) => <input {...p} inputMode="decimal" value={maxGb} onChange={(e) => setMaxGb(e.target.value)} />}
          </Field>
        </>
      )}
      <Field label={t("overdracht.expiry")}>
        {(p) => (
          <select {...p} value={days} onChange={(e) => setDays(e.target.value)}>
            {EXPIRY_DAYS.map((d) => (
              <option key={d} value={String(d)}>
                {d === 1 ? t("overdracht.expiry1") : t("overdracht.expiryDays", { n: d })}
              </option>
            ))}
            <option value="0">{t("overdracht.expiryNever")}</option>
          </select>
        )}
      </Field>
      <Field label={t("overdracht.password")}>
        {(p) => (
          <input {...p} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        )}
      </Field>
      <label>
        <input type="checkbox" checked={deleteFiles} onChange={(e) => setDeleteFiles(e.target.checked)} /> {t("overdracht.deleteFiles")}
      </label>
      <label>
        <input type="checkbox" checked={notifyMe} onChange={(e) => setNotifyMe(e.target.checked)} /> {t("overdracht.notifyMe")}
      </label>
      {kind === "send" && (
        <label>
          <input type="checkbox" checked={e2e} onChange={(e) => setE2e(e.target.checked)} /> {t("overdracht.e2e")}
          <span className="muted"> {t("overdracht.e2eHint")}</span>
        </label>
      )}
      <details>
        <summary>{t("overdracht.advanced")}</summary>
        <Advanced ips={ips} setIps={setIps} from={from} setFrom={setFrom} rate={rate} setRate={setRate} />
      </details>
      {progress && <Progress {...progress} />}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" variant="primary" busy={busy}>
          {kind === "send" ? t("overdracht.create") : t("overdracht.createReceive")}
        </Button>{" "}
        <Button onClick={onCancel} disabled={busy}>
          {t("overdracht.cancel")}
        </Button>
      </p>
    </form>
  );
}

/** De extra grenzen: IP-adressen, beschikbaar vanaf, bandbreedte. */
function Advanced(p: {
  ips: string;
  setIps: (v: string) => void;
  from: string;
  setFrom: (v: string) => void;
  rate: string;
  setRate: (v: string) => void;
}): JSX.Element {
  return (
    <div className="stack">
      <Field label={t("overdracht.allowedIps")} hint={t("overdracht.allowedIpsHint")}>
        {(f) => <textarea {...f} rows={2} value={p.ips} placeholder="192.168.1.0/24" onChange={(e) => p.setIps(e.target.value)} />}
      </Field>
      <Field label={t("overdracht.availableFrom")} hint={t("overdracht.limitHint")}>
        {(f) => <input {...f} type="datetime-local" value={p.from} onChange={(e) => p.setFrom(e.target.value)} />}
      </Field>
      <Field label={t("overdracht.rate")} hint={t("overdracht.rateHint")}>
        {(f) => <input {...f} type="number" min={8} value={p.rate} onChange={(e) => p.setRate(e.target.value)} />}
      </Field>
    </div>
  );
}

/** Een QR-code van een link, in een venster, met downloaden als SVG. */
function QrDialog({ url, title, onClose }: { url: string; title: string; onClose: () => void }): JSX.Element {
  const svg = useMemo(() => {
    try {
      return toSvg(qrRows(url), DEFAULT_STYLE, 320);
    } catch {
      return "";
    }
  }, [url]);
  const href = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  return (
    <Dialog
      title={t("overdracht.qrTitle", { title })}
      onClose={onClose}
      size="s"
      actions={
        <a className="btn" href={href} download="overdracht-qr.svg">
          {t("overdracht.qrSave")}
        </a>
      }
    >
      <img className="overdracht-qr" src={href} alt={t("overdracht.qr")} width={320} height={320} />
      <p className="muted">{t("overdracht.qrHint")}</p>
    </Dialog>
  );
}

/** Kopiëren, QR, delen en mailen van één link. */
function LinkTools({ url, title, message }: { url: string; title: string; message: string }): JSX.Element {
  const [copied, setCopied] = useState(false);
  const [qr, setQr] = useState(false);
  const shareable = typeof navigator !== "undefined" && "share" in navigator;
  return (
    <>
      <Button
        icon="copy"
        onClick={() =>
          void copy(url).then((ok) => {
            setCopied(ok);
            setTimeout(() => setCopied(false), 2000);
          })
        }
      >
        {copied ? t("overdracht.copied") : t("overdracht.copy")}
      </Button>
      <Button icon="qr" onClick={() => setQr(true)}>
        {t("overdracht.qr")}
      </Button>
      {shareable && (
        <Button icon="share" onClick={() => void navigator.share({ title, url }).catch(() => {})}>
          {t("overdracht.share")}
        </Button>
      )}
      <a className="btn" href={`mailto:?subject=${encodeURIComponent(title)}&body=${encodeURIComponent(`${message ? `${message}\n\n` : ""}${url}`)}`}>
        {t("overdracht.mail")}
      </a>
      {qr && <QrDialog url={url} title={title} onClose={() => setQr(false)} />}
    </>
  );
}

const LOG_EVENTS = ["open", "download", "zip", "resume", "upload", "password"] as const;

function Detail({ id }: { id: string }): JSX.Element {
  const [x, setX] = useState<Transfer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState<File[]>([]);
  const [filter, setFilter] = useState("");
  const keyText = useMemo(() => storedKey(id), [id]);
  const [names, setNames] = useState<Manifest | null>(null);
  const [progress, setProgress] = useState<{ name: string; fraction: number } | null>(null);

  const reload = useCallback(() => {
    api.request<Transfer>("GET", `${API}/${id}`).then(setX, (e) => setError(errorText(e)));
  }, [id]);
  useEffect(reload, [reload]);
  useReloadOn((e) => e.type === "overdracht" && (e.data as { id?: string } | undefined)?.id === id, reload, 500);
  const meta = x?.e2e ? x.e2e_meta : null;
  useEffect(() => {
    if (!meta || !keyText) {
      setNames(null);
      return;
    }
    let alive = true;
    importKey(keyText)
      .then((k) => openManifest(k, meta))
      .then(
        (m) => alive && setNames(m),
        () => alive && setNames(null),
      );
    return () => {
      alive = false;
    };
  }, [meta, keyText]);

  if (error) {
    return (
      <main className="wide overdracht">
        <PageTitle>{t("overdracht.title")}</PageTitle>
        <p role="alert">{error}</p>
        <Link to="/overdracht">{t("overdracht.back")}</Link>
      </main>
    );
  }
  if (!x) return <Spinner />;
  // e2e: de sleutel hoort in het #-deel; zonder sleutel in deze browser is de link onbruikbaar
  const withKey = (u: string) => (x.e2e && keyText ? `${absolute(u)}#k=${keyText}` : absolute(u));
  const url = withKey(x.url);
  const shownLog = (x.log ?? []).filter((l) => !filter || l.event === filter);

  async function remove(withFiles: boolean) {
    if (!x) return;
    const ok = await confirm({
      title: t("overdracht.remove"),
      message: t("overdracht.removeConfirm", { title: x.title }),
      confirm: t("overdracht.remove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/${x.id}${withFiles ? "?bestanden=1" : ""}`);
      navigate("/overdracht");
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function clearLog(days?: number) {
    if (!x) return;
    const message = days ? t("overdracht.clearLogOlderConfirm", { n: days }) : t("overdracht.clearLogConfirm");
    if (!(await confirm({ title: t("overdracht.clearLog"), message, confirm: t("overdracht.clearLog"), danger: true }))) return;
    await api.request("DELETE", `${API}/${x.id}/log${days ? `?ouder_dan=${days}` : ""}`).catch(() => {});
    reload();
  }

  async function upload() {
    if (!x || !adding.length) return;
    try {
      if (x.e2e) {
        if (!keyText) throw new Error(t("overdracht.e2eNoKey"));
        const key = await importKey(keyText);
        const added = await uploadEncrypted(sendClient(x.id), adding, key, (name, fraction) => setProgress({ name, fraction }), x.id);
        // De lijst opnieuw ophalen vlak voor het bewaren: iemand anders kan intussen iets toegevoegd hebben
        const fresh = await api.request<Transfer>("GET", `${API}/${x.id}`);
        const current = await openManifest(key, fresh.e2e_meta);
        await api.request("PATCH", `${API}/${x.id}`, { e2e_meta: await sealManifest(key, { ...current, ...added }) });
      } else {
        await uploadAll(sendClient(x.id), adding, (name, fraction) => setProgress({ name, fraction }), x.id);
      }
      setAdding([]);
      setProgress(null);
      reload();
    } catch (e) {
      setError(errorText(e));
    }
  }

  const fileName = (path: string) => {
    const real = names?.[path.split("/").pop() ?? ""];
    return real ? real.path : path;
  };
  return (
    <main className="wide overdracht">
      <PageTitle>{x.title}</PageTitle>
      <p>
        <Link to="/overdracht">{t("overdracht.back")}</Link>
      </p>
      <p className="muted">
        {t(`overdracht.kind.${x.kind}`)} · {stateLabel(x)}
        {x.kind === "send" &&
          ` · ${t("overdracht.colDownloads")}: ${
            x.max_downloads ? t("overdracht.downloadsOf", { n: x.downloads, max: x.max_downloads }) : x.downloads
          }`}
        {` · ${t("overdracht.colExpires")}: ${x.expires_at ? fmt.dateTime(x.expires_at) : t("overdracht.never")}`}
        {x.available_from && ` · ${t("overdracht.availableFromShort", { when: fmt.dateTime(x.available_from) })}`}
        {x.e2e && ` · ${t("overdracht.e2eShort")}`}
      </p>
      {x.e2e && !keyText && (
        <p role="alert" className="field-error">
          {t("overdracht.e2eNoKey")}
        </p>
      )}
      {x.e2e && keyText && <p className="muted">{t("overdracht.e2eKeyHint")}</p>}
      <div className="overdracht-link">
        <input readOnly value={url} aria-label={t("overdracht.link")} onFocus={(e) => e.target.select()} />
        <LinkTools url={url} title={x.title} message={x.message} />
        {x.folder_id && (
          <Link className="btn" to={`/map/${x.folder_id}`}>
            {t("overdracht.openFolder")}
          </Link>
        )}
      </div>

      <h2>{t("overdracht.files")}</h2>
      {x.files?.length ? (
        <table className="table">
          <tbody>
            {x.files.map((f) => (
              <tr key={f.id}>
                <td>{fileName(f.path)}</td>
                <td>{fmt.bytes(f.size)}</td>
                <td>
                  {x.kind === "send" && !x.has_password && !x.e2e && (
                    <button
                      type="button"
                      className="link"
                      title={t("overdracht.directHint")}
                      onClick={() => void copy(absolute(`${API}/publiek/direct/${x.url.slice(3)}/${f.id}/${encodeURIComponent(f.path.split("/").pop() ?? "")}`))}
                    >
                      {t("overdracht.direct")}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="muted">{t("overdracht.public.empty")}</p>
      )}
      {x.kind === "send" && (
        <details className="overdracht-add">
          <summary>{t("overdracht.addFiles")}</summary>
          <FilePicker files={adding} onFiles={setAdding} />
          {progress && <Progress {...progress} />}
          <Button variant="primary" disabled={!adding.length} onClick={() => void upload()}>
            {t("overdracht.addFiles")}
          </Button>
        </details>
      )}

      {x.kind === "send" && <Links x={x} withKey={withKey} onSaved={setX} />}
      {x.kind === "send" && !x.e2e && <NasAccess x={x} onSaved={setX} />}

      <Settings x={x} onSaved={setX} />

      <h2>{t("overdracht.log")}</h2>
      {x.log?.length ? (
        <>
          <p className="row">
            <label>
              {t("overdracht.logFilter")}{" "}
              <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">{t("overdracht.logAll")}</option>
                {LOG_EVENTS.map((ev) => (
                  <option key={ev} value={ev}>
                    {t(`overdracht.event.${ev}`)}
                  </option>
                ))}
              </select>
            </label>
          </p>
          <table className="table overdracht-log">
            <thead>
              <tr>
                <th scope="col">{t("overdracht.logAt")}</th>
                <th scope="col">{t("overdracht.logEvent")}</th>
                <th scope="col">{t("overdracht.logName")}</th>
                <th scope="col">{t("overdracht.logIp")}</th>
                <th scope="col">{t("overdracht.logAgent")}</th>
              </tr>
            </thead>
            <tbody>
              {shownLog.map((l, i) => (
                <tr key={`${l.at}-${i}`}>
                  <td>{fmt.dateTime(l.at)}</td>
                  <td>
                    {t(`overdracht.event.${l.event}`)}
                    {l.counted && <span className="muted"> ({t("overdracht.counted")})</span>}
                    {l.via !== "web" && <span className="muted"> · {t(`overdracht.via.${l.via}`)}</span>}
                    {l.link && <span className="muted"> · {t("overdracht.forWhom", { name: l.link })}</span>}
                  </td>
                  <td>
                    {l.name ?? ""}
                    {l.size != null && <span className="muted"> {fmt.bytes(l.size)}</span>}
                  </td>
                  <td>{l.ip}</td>
                  <td className="overdracht-agent" title={l.user_agent}>
                    {l.user_agent}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="row">
            <Button onClick={() => void clearLog()}>{t("overdracht.clearLog")}</Button>{" "}
            {[2, 7, 14, 30].map((d) => (
              <Button key={d} onClick={() => void clearLog(d)}>
                {t("overdracht.clearLogOlder", { n: d })}
              </Button>
            ))}
          </p>
        </>
      ) : (
        <p className="muted">{t("overdracht.logEmpty")}</p>
      )}

      <h2>{t("overdracht.remove")}</h2>
      <p className="row">
        <Button variant="danger" onClick={() => void remove(false)}>
          {t("overdracht.remove")}
        </Button>{" "}
        <Button variant="danger" onClick={() => void remove(true)}>
          {t("overdracht.removeFiles")}
        </Button>
      </p>
    </main>
  );
}

function Settings({ x, onSaved }: { x: Transfer; onSaved: (x: Transfer) => void }): JSX.Element {
  const [title, setTitle] = useState(x.title);
  const [message, setMessage] = useState(x.message);
  const [maxDownloads, setMaxDownloads] = useState(x.max_downloads ? String(x.max_downloads) : "");
  const [maxFiles, setMaxFiles] = useState(x.max_files ? String(x.max_files) : "");
  const [maxGb, setMaxGb] = useState(x.max_bytes ? String(+(x.max_bytes / 1024 ** 3).toFixed(2)) : "");
  const [expires, setExpires] = useState(x.expires_at ? toLocalInput(x.expires_at) : "");
  const [password, setPassword] = useState("");
  const [deleteFiles, setDeleteFiles] = useState(x.delete_files);
  const [notifyMe, setNotifyMe] = useState(x.notify);
  const [reset, setReset] = useState(false);
  const [ips, setIps] = useState(x.allowed_ips);
  const [from, setFrom] = useState(x.available_from ? toLocalInput(x.available_from) : "");
  const [rate, setRate] = useState(x.rate_kbps ? String(x.rate_kbps) : "");
  const [state, setState] = useState<string | null>(null);

  async function save(e: FormEvent, removePassword = false) {
    e.preventDefault();
    const gb = Number(maxGb.replace(",", "."));
    const body: Record<string, unknown> = {
      title,
      message,
      expires_at: expires ? new Date(expires).toISOString() : null,
      delete_files: deleteFiles,
      notify: notifyMe,
      reset_downloads: reset,
      allowed_ips: ips,
      available_from: fromLocalInput(from),
      rate_kbps: numberOrNull(rate),
    };
    if (x.kind === "send") body.max_downloads = numberOrNull(maxDownloads);
    else {
      body.max_files = numberOrNull(maxFiles);
      body.max_bytes = maxGb.trim() && gb > 0 ? Math.floor(gb * 1024 ** 3) : null;
    }
    if (removePassword) body.password = "";
    else if (password) body.password = password;
    try {
      onSaved(await api.request<Transfer>("PATCH", `${API}/${x.id}`, body));
      setPassword("");
      setReset(false);
      setState(t("overdracht.saved"));
    } catch (err) {
      setState(errorText(err));
    }
  }

  return (
    <details className="overdracht-settings">
      <summary>
        <h2>{t("overdracht.settings")}</h2>
      </summary>
      <form className="stack overdracht-form" onSubmit={(e) => void save(e)}>
        <Field label={t("overdracht.formTitle")}>{(p) => <input {...p} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        <Field label={t("overdracht.formMessage")}>
          {(p) => <textarea {...p} rows={3} value={message} onChange={(e) => setMessage(e.target.value)} />}
        </Field>
        {x.kind === "send" ? (
          <Field label={t("overdracht.maxDownloads")} hint={t("overdracht.maxDownloadsHint")}>
            {(p) => <input {...p} type="number" min={1} value={maxDownloads} onChange={(e) => setMaxDownloads(e.target.value)} />}
          </Field>
        ) : (
          <>
            <Field label={t("overdracht.maxFiles")} hint={t("overdracht.limitHint")}>
              {(p) => <input {...p} type="number" min={1} value={maxFiles} onChange={(e) => setMaxFiles(e.target.value)} />}
            </Field>
            <Field label={t("overdracht.maxGb")} hint={t("overdracht.limitHint")}>
              {(p) => <input {...p} inputMode="decimal" value={maxGb} onChange={(e) => setMaxGb(e.target.value)} />}
            </Field>
          </>
        )}
        <Field label={t("overdracht.colExpires")} hint={t("overdracht.limitHint")}>
          {(p) => <input {...p} type="datetime-local" value={expires} onChange={(e) => setExpires(e.target.value)} />}
        </Field>
        <Field label={t("overdracht.password")} hint={x.has_password ? t("overdracht.hasPassword") : undefined}>
          {(p) => (
            <input {...p} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
        </Field>
        <label>
          <input type="checkbox" checked={deleteFiles} onChange={(e) => setDeleteFiles(e.target.checked)} /> {t("overdracht.deleteFiles")}
        </label>
        <label>
          <input type="checkbox" checked={notifyMe} onChange={(e) => setNotifyMe(e.target.checked)} /> {t("overdracht.notifyMe")}
        </label>
        {x.kind === "send" && (
          <label>
            <input type="checkbox" checked={reset} onChange={(e) => setReset(e.target.checked)} /> {t("overdracht.resetDownloads")}
          </label>
        )}
        <Advanced ips={ips} setIps={setIps} from={from} setFrom={setFrom} rate={rate} setRate={setRate} />
        {state && <p role="status">{state}</p>}
        <p>
          <Button type="submit" variant="primary">
            {t("overdracht.save")}
          </Button>{" "}
          {x.has_password && <Button onClick={(e) => void save(e, true)}>{t("overdracht.removePassword")}</Button>}
        </p>
      </form>
    </details>
  );
}

/** Ook via SFTP, SMB, FTP en NFS (app/overdracht_nas.py): een eigen login, alleen deze map. */
function NasAccess({ x, onSaved }: { x: Transfer; onSaved: (x: Transfer) => void }): JSX.Element {
  const [password, setPassword] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function on() {
    if (x.nas && !(await confirm({ title: t("overdracht.nasNew"), message: t("overdracht.nasNewConfirm"), confirm: t("overdracht.nasNew") })))
      return;
    try {
      const out = await api.request<Transfer>("POST", `${API}/${x.id}/nas`);
      setPassword(out.nas?.password ?? null);
      onSaved(out);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function off() {
    await api.request("DELETE", `${API}/${x.id}/nas`).catch(() => {});
    setPassword(null);
    onSaved(await api.request<Transfer>("GET", `${API}/${x.id}`));
  }

  const paths = Object.entries(x.nas?.paths ?? {});
  return (
    <section>
      <h2>{t("overdracht.nas")}</h2>
      <p className="muted">{t("overdracht.nasHint")}</p>
      {x.nas ? (
        <>
          <p>
            {t("overdracht.nasLogin")}: <code>{x.nas.login}</code>
            {password && (
              <>
                {" · "}
                {t("overdracht.nasPassword")}: <code>{password}</code> <Button onClick={() => void copy(password)}>{t("overdracht.copy")}</Button>
              </>
            )}
          </p>
          {password && <p className="muted">{t("overdracht.nasPasswordOnce")}</p>}
          {paths.length ? (
            <ul>
              {paths.map(([proto, path]) => (
                <li key={proto}>
                  <strong>{t(`overdracht.via.${proto}` as "overdracht.via.smb")}</strong>: <code>{path}</code>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">{t("overdracht.nasNoProtocols")}</p>
          )}
          {!x.allowed_ips && <p className="muted">{t("overdracht.nasNfsHint")}</p>}
          <p className="row">
            <Button onClick={() => void on()}>{t("overdracht.nasNew")}</Button>{" "}
            <Button variant="danger" onClick={() => void off()}>
              {t("overdracht.nasOff")}
            </Button>
          </p>
        </>
      ) : (
        <Button onClick={() => void on()}>{t("overdracht.nasOn")}</Button>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

/** Een link per ontvanger: elk een naam en een eigen maximum; het log zegt wie. */
function Links({ x, withKey, onSaved }: { x: Transfer; withKey: (u: string) => string; onSaved: (x: Transfer) => void }): JSX.Element {
  const [label, setLabel] = useState("");
  const [max, setMax] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!label.trim()) return;
    try {
      onSaved(await api.request<Transfer>("POST", `${API}/${x.id}/links`, { label: label.trim(), max_downloads: numberOrNull(max) }));
      setLabel("");
      setMax("");
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function remove(linkId: string, name: string) {
    if (!(await confirm({ title: t("overdracht.linkRemove"), message: t("overdracht.linkRemoveConfirm", { name }), confirm: t("overdracht.linkRemove"), danger: true })))
      return;
    await api.request("DELETE", `${API}/${x.id}/links/${linkId}`).catch(() => {});
    onSaved(await api.request<Transfer>("GET", `${API}/${x.id}`));
  }

  return (
    <section>
      <h2>{t("overdracht.links")}</h2>
      <p className="muted">{t("overdracht.linksHint")}</p>
      {x.links?.length ? (
        <table className="table">
          <tbody>
            {x.links.map((l) => {
              const url = withKey(l.url);
              return (
                <tr key={l.id}>
                  <td>{l.label}</td>
                  <td>{l.max_downloads ? t("overdracht.downloadsOf", { n: l.downloads, max: l.max_downloads }) : l.downloads}</td>
                  <td className="overdracht-link">
                    <LinkTools url={url} title={`${x.title} (${l.label})`} message={x.message} />
                    <Button variant="danger" onClick={() => void remove(l.id, l.label)}>
                      {t("overdracht.linkRemove")}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}
      <form className="row" onSubmit={(e) => void add(e)}>
        <input value={label} maxLength={100} placeholder={t("overdracht.linkLabel")} aria-label={t("overdracht.linkLabel")} onChange={(e) => setLabel(e.target.value)} />{" "}
        <input
          type="number"
          min={1}
          value={max}
          placeholder={t("overdracht.maxDownloads")}
          aria-label={t("overdracht.maxDownloads")}
          onChange={(e) => setMax(e.target.value)}
        />{" "}
        <Button type="submit" disabled={!label.trim()}>
          {t("overdracht.linkAdd")}
        </Button>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

/** ISO → waarde voor <input type="datetime-local"> in de lokale tijd. */
function toLocalInput(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
