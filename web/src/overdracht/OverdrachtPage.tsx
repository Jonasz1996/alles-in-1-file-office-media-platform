// /overdracht (plugin overdracht, docs/overdracht.md): de Gokapi- en WeTransfer-vervanger.
// Overzicht van je overdrachten, een nieuwe maken (bestanden versturen of een ontvangstlink) en
// per overdracht de link, de instellingen, de bestanden en het log van elke download.
// Een eigen chunk: alleen als de plugin aan staat (menu-item), anders nooit geladen.

import { type DragEvent, type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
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
import { absolute, API, copy, type Transfer, TUS, tusClient, tusMeta, uploadAll } from "./common";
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
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [maxDownloads, setMaxDownloads] = useState("");
  const [maxFiles, setMaxFiles] = useState("");
  const [maxGb, setMaxGb] = useState("");
  const [days, setDays] = useState("7");
  const [password, setPassword] = useState("");
  const [deleteFiles, setDeleteFiles] = useState(true);
  const [notifyMe, setNotifyMe] = useState(false);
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
      const created = await api.request<Transfer>("POST", API, {
        kind,
        title: title.trim() || files[0]?.name || t("overdracht.title"),
        message,
        password: password || null,
        expires_at: expiryFrom(days),
        max_downloads: kind === "send" ? numberOrNull(maxDownloads) : null,
        max_files: kind === "receive" ? numberOrNull(maxFiles) : null,
        max_bytes: kind === "receive" && maxGb.trim() && gb > 0 ? Math.floor(gb * 1024 ** 3) : null,
        delete_files: deleteFiles,
        notify: notifyMe,
      });
      if (kind === "send") {
        await uploadAll(sendClient(created.id), files, (name, fraction) => setProgress({ name, fraction }), created.id);
      }
      navigate(`/overdracht/${created.id}`);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <form className="stack overdracht-form" onSubmit={submit}>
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

function Detail({ id }: { id: string }): JSX.Element {
  const [x, setX] = useState<Transfer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [adding, setAdding] = useState<File[]>([]);
  const [progress, setProgress] = useState<{ name: string; fraction: number } | null>(null);

  const reload = useCallback(() => {
    api.request<Transfer>("GET", `${API}/${id}`).then(setX, (e) => setError(errorText(e)));
  }, [id]);
  useEffect(reload, [reload]);
  useReloadOn((e) => e.type === "overdracht" && (e.data as { id?: string } | undefined)?.id === id, reload, 500);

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
  const url = absolute(x.url);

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

  async function clearLog() {
    if (!x) return;
    if (!(await confirm({ title: t("overdracht.clearLog"), message: t("overdracht.clearLogConfirm"), confirm: t("overdracht.clearLog"), danger: true })))
      return;
    await api.request("DELETE", `${API}/${x.id}/log`).catch(() => {});
    reload();
  }

  async function upload() {
    if (!x || !adding.length) return;
    try {
      await uploadAll(sendClient(x.id), adding, (name, fraction) => setProgress({ name, fraction }), x.id);
      setAdding([]);
      setProgress(null);
      reload();
    } catch (e) {
      setError(errorText(e));
    }
  }

  const shareable = typeof navigator !== "undefined" && "share" in navigator;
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
      </p>
      <div className="overdracht-link">
        <input readOnly value={url} aria-label={t("overdracht.link")} onFocus={(e) => e.target.select()} />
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
        {shareable && (
          <Button icon="share" onClick={() => void navigator.share({ title: x.title, url }).catch(() => {})}>
            {t("overdracht.share")}
          </Button>
        )}
        <a className="btn" href={`mailto:?subject=${encodeURIComponent(x.title)}&body=${encodeURIComponent(`${x.message ? `${x.message}\n\n` : ""}${url}`)}`}>
          {t("overdracht.mail")}
        </a>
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
                <td>{f.path}</td>
                <td>{fmt.bytes(f.size)}</td>
                <td>
                  {x.kind === "send" && !x.has_password && (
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

      <Settings x={x} onSaved={setX} />

      <h2>{t("overdracht.log")}</h2>
      {x.log?.length ? (
        <>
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
              {x.log.map((l, i) => (
                <tr key={`${l.at}-${i}`}>
                  <td>{fmt.dateTime(l.at)}</td>
                  <td>
                    {t(`overdracht.event.${l.event}`)}
                    {l.counted && <span className="muted"> ({t("overdracht.counted")})</span>}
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
          <Button onClick={() => void clearLog()}>{t("overdracht.clearLog")}</Button>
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

/** ISO → waarde voor <input type="datetime-local"> in de lokale tijd. */
function toLocalInput(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
