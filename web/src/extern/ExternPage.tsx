// /extern (plugin extern, docs/externe-opslag.md): het tabblad Externe opslag in Bestanden.
// Zonder id: je verbindingen (toevoegen, bewerken, verwijderen). Met id: de bestanden op die
// server doorbladeren, openen, bewerken (tekst), uploaden, hernoemen, verwijderen en kopiëren
// van en naar je eigen bestanden. Een eigen chunk: alleen als de plugin aan staat.

import { type ChangeEvent, type FormEvent, type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { SharedTabs } from "../shares/SharedTabs";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Icon, type IconName } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./extern.css";
import { type Failure, failure } from "./failure";

const API = "/api/v1/extern";
type Kind = "smb" | "sftp" | "ftp" | "ftps" | "nfs";
const KINDS: Kind[] = ["smb", "sftp", "ftps", "ftp", "nfs"];
const PORTS: Record<Kind, number> = { smb: 445, sftp: 22, ftp: 21, ftps: 21, nfs: 2049 };
const TEXT_MAX = 2 * 1024 * 1024;
const TEXT_EXT =
  /\.(txt|md|markdown|csv|tsv|json|xml|ya?ml|toml|ini|conf|cfg|env|log|sh|bash|py|js|ts|tsx|jsx|css|html?|sql|php|java|kt|c|h|cpp|go|rs|rb|lua|bat|ps1|srt|vtt|nfo|properties)$/i;

export interface Connection {
  id: string;
  name: string;
  kind: Kind;
  host: string;
  port: number;
  share: string;
  path: string;
  username: string;
  domain: string;
  uid: number;
  gid: number;
  readonly: boolean;
  has_password: boolean;
  has_key: boolean;
  host_key: string;
}

interface Entry {
  name: string;
  is_dir: boolean;
  size: number;
  mtime: string | null;
}

interface Listing {
  path: string;
  readonly: boolean;
  entries: Entry[];
  truncated: boolean;
}

export default function ExternPage({ params }: RouteProps): JSX.Element {
  const id = params.id;
  return (
    <main className="wide extern">
      <PageTitle>{t("extern.title")}</PageTitle>
      <SharedTabs current="extern" />
      {id ? <Browse key={id} id={id} /> : <Connections />}
    </main>
  );
}

function iconOf(e: Entry): IconName {
  if (e.is_dir) return "folder";
  const n = e.name.toLowerCase();
  if (/\.(jpe?g|png|gif|webp|heic|bmp|svg|tiff?)$/.test(n)) return "image";
  if (/\.(mp4|mkv|mov|avi|webm|m4v|ts)$/.test(n)) return "video";
  if (/\.(mp3|flac|wav|ogg|m4a|aac|opus)$/.test(n)) return "audio";
  if (n.endsWith(".pdf")) return "pdf";
  if (/\.(zip|7z|rar|tar|gz|xz|bz2)$/.test(n)) return "archive";
  if (/\.(docx?|odt|xlsx?|ods|pptx?|odp|rtf)$/.test(n)) return "document";
  return "file";
}

/** Een fout met de SMB-code, de stap en een tip (zie failure.ts). */
function FailureText({ f }: { f: Failure }): JSX.Element {
  return (
    <div role="alert" className="extern-error" data-extern="error">
      <p>{f.text}</p>
      {f.detail && (
        <p className="extern-detail" data-extern="detail">
          {f.detail}
        </p>
      )}
      {f.tip && (
        <p className="extern-tip" data-extern="tip">
          {f.tip}
        </p>
      )}
    </div>
  );
}

type Outcome = { ok: true; text: string } | { ok: false; failure: Failure };

// -- verbindingen -----------------------------------------------------------------------------------

function Connections(): JSX.Element {
  const [items, setItems] = useState<Connection[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<Connection | "new" | null>(null);

  const reload = useCallback(() => {
    api.request<Connection[]>("GET", `${API}/connections`).then(setItems, (e) => setError(errorText(e)));
  }, []);
  useEffect(reload, [reload]);

  async function remove(c: Connection): Promise<void> {
    const ok = await confirm({
      title: t("extern.removeTitle", { name: c.name }),
      message: t("extern.removeText"),
      confirm: t("extern.remove"),
      danger: true,
    });
    if (!ok) return;
    try {
      await api.request("DELETE", `${API}/connections/${c.id}`);
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <>
      <p className="muted">{t("extern.intro")}</p>
      <p>
        <Button variant="primary" icon="link" onClick={() => setForm("new")}>
          {t("extern.add")}
        </Button>
      </p>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <Spinner />}
      {items?.length === 0 && (
        <EmptyState icon="folder" title={t("extern.none")}>
          <p>{t("extern.noneText")}</p>
        </EmptyState>
      )}
      {items && items.length > 0 && (
        <ul className="extern-list">
          {items.map((c) => (
            <li key={c.id} className="extern-card">
              <Link to={`/extern/${c.id}`} className="extern-card-main">
                <Icon name="folder" size={32} />
                <span>
                  <strong>{c.name}</strong>
                  <span className="muted">
                    {t(`extern.kind.${c.kind}`)} · {c.host}
                    {c.share ? ` · ${c.share}` : ""}
                    {c.readonly ? ` · ${t("extern.readonly")}` : ""}
                  </span>
                </span>
              </Link>
              <span className="extern-card-actions">
                <Button variant="ghost" icon="settings" onClick={() => setForm(c)}>
                  {t("extern.edit")}
                </Button>
                <Button variant="ghost" icon="trash" onClick={() => void remove(c)}>
                  {t("extern.remove")}
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {form && (
        <ConnectionForm
          initial={form === "new" ? null : form}
          onClose={() => setForm(null)}
          onSaved={(c) => {
            setForm(null);
            reload();
            if (form === "new") navigate(`/extern/${c.id}`);
          }}
        />
      )}
    </>
  );
}

function ConnectionForm({
  initial,
  onClose,
  onSaved,
}: {
  initial: Connection | null;
  onClose(): void;
  onSaved(c: Connection): void;
}): JSX.Element {
  const [kind, setKind] = useState<Kind>(initial?.kind ?? "smb");
  const [name, setName] = useState(initial?.name ?? "");
  const [host, setHost] = useState(initial?.host ?? "");
  const [port, setPort] = useState(initial && initial.port !== PORTS[initial.kind] ? String(initial.port) : "");
  const [share, setShare] = useState(initial?.share ?? "");
  const [path, setPath] = useState(initial?.path ?? "/");
  const [username, setUsername] = useState(initial?.username ?? "");
  const [domain, setDomain] = useState(initial?.domain ?? "");
  const [password, setPassword] = useState("");
  const [clearPassword, setClearPassword] = useState(false);
  const [privateKey, setPrivateKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [uid, setUid] = useState(String(initial?.uid ?? 1000));
  const [gid, setGid] = useState(String(initial?.gid ?? 1000));
  const [readonly, setReadonly] = useState(initial?.readonly ?? false);
  const [forgetKey, setForgetKey] = useState(false);
  const [busy, setBusy] = useState<"test" | "save" | "shares" | null>(null);
  const [result, setResult] = useState<Outcome | null>(null);
  // SMB: de shares van de server (Shares ophalen), om er een te kiezen zoals in Dolphin
  const [shares, setShares] = useState<string[] | null>(null);

  function body(): Record<string, unknown> {
    return {
      name,
      kind,
      host: host.trim(),
      port: port.trim() ? Number(port) : 0,
      share,
      path: path || "/",
      username,
      domain,
      uid: Number(uid) || 0,
      gid: Number(gid) || 0,
      readonly,
      password,
      private_key: privateKey,
      clear_password: clearPassword,
      clear_key: clearKey,
      forget_host_key: forgetKey,
    };
  }

  async function test(): Promise<void> {
    setBusy("test");
    setResult(null);
    try {
      const r = await api.request<{ count: number }>("POST", `${API}/test`, { ...body(), id: initial?.id ?? null });
      setResult({ ok: true, text: t("extern.testOk", { n: r.count }) });
    } catch (e) {
      setResult({ ok: false, failure: failure(e, kind) });
    } finally {
      setBusy(null);
    }
  }

  async function fetchShares(): Promise<void> {
    setBusy("shares");
    setResult(null);
    try {
      const r = await api.request<{ shares: string[] }>("POST", `${API}/shares`, { ...body(), id: initial?.id ?? null });
      setShares(r.shares);
    } catch (e) {
      setShares(null);
      setResult({ ok: false, failure: failure(e, kind) });
    } finally {
      setBusy(null);
    }
  }

  async function save(e: FormEvent | null, untested = false): Promise<void> {
    e?.preventDefault();
    setBusy("save");
    setResult(null);
    try {
      const c = initial
        ? await api.request<Connection>("PUT", `${API}/connections/${initial.id}`, body())
        : await api.request<Connection>("POST", `${API}/connections${untested ? "?test=false" : ""}`, body());
      toast(t("extern.saved"));
      onSaved(c);
    } catch (err) {
      setResult({ ok: false, failure: failure(err, kind) });
    } finally {
      setBusy(null);
    }
  }

  const share_ = kind === "smb" || kind === "nfs";
  return (
    <Dialog title={initial ? t("extern.formEdit") : t("extern.formNew")} onClose={onClose} size="m">
      <form className="extern-form" onSubmit={(e) => void save(e)}>
        <Field label={t("extern.fKind")}>
          {(p) => (
            <select
              {...p}
              value={kind}
              onChange={(e) => {
                setKind(e.target.value as Kind);
                setShares(null);
              }}
            >
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`extern.kind.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        {kind === "ftp" && <p className="extern-warning">{t("extern.plainWarning")}</p>}
        <Field label={t("extern.fName")} hint={t("extern.fNameHint")}>
          {(p) => <input {...p} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <div className="extern-row">
          <Field label={t("extern.fHost")}>
            {(p) => (
              <input
                {...p}
                required
                value={host}
                onChange={(e) => {
                  setHost(e.target.value);
                  setShares(null);
                }}
                data-autofocus
              />
            )}
          </Field>
          <Field label={t("extern.fPort")} hint={t("extern.fPortHint", { port: PORTS[kind] })}>
            {(p) => <input {...p} inputMode="numeric" value={port} onChange={(e) => setPort(e.target.value)} />}
          </Field>
        </div>
        {share_ && (
          <Field
            label={kind === "smb" ? t("extern.fShare") : t("extern.fExport")}
            hint={kind === "smb" ? t("extern.fShareHint") : t("extern.fExportHint")}
          >
            {(p) => <input {...p} placeholder={kind === "smb" ? t("extern.fSharePlaceholder") : undefined} value={share} onChange={(e) => setShare(e.target.value)} />}
          </Field>
        )}
        {kind === "smb" && (
          <div className="extern-shares" data-extern="shares">
            <Button
              icon="search"
              onClick={() => void fetchShares()}
              busy={busy === "shares"}
              disabled={busy !== null || !host.trim()}
            >
              {t("extern.fetchShares")}
            </Button>
            {shares?.length === 0 && <span className="muted">{t("extern.noShares")}</span>}
            {shares && shares.length > 0 && (
              <span className="extern-share-pick" role="group" aria-label={t("extern.pickShare")}>
                <Button variant="ghost" aria-pressed={share === ""} onClick={() => setShare("")}>
                  {t("extern.wholeServer")}
                </Button>
                {shares.map((s) => (
                  <Button key={s} variant="ghost" aria-pressed={share === s} onClick={() => setShare(s)}>
                    {s}
                  </Button>
                ))}
              </span>
            )}
          </div>
        )}
        <Field label={t("extern.fPath")} hint={t("extern.fPathHint")}>
          {(p) => <input {...p} value={path} onChange={(e) => setPath(e.target.value)} />}
        </Field>
        {kind === "nfs" ? (
          <>
            <div className="extern-row">
              <Field label={t("extern.fUid")}>
                {(p) => <input {...p} inputMode="numeric" value={uid} onChange={(e) => setUid(e.target.value)} />}
              </Field>
              <Field label={t("extern.fGid")}>
                {(p) => <input {...p} inputMode="numeric" value={gid} onChange={(e) => setGid(e.target.value)} />}
              </Field>
            </div>
            <p className="muted">{t("extern.fUidHint")}</p>
          </>
        ) : (
          <>
            <div className="extern-row">
              <Field label={t("extern.fUser")}>
                {(p) => (
                  <input {...p} autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />
                )}
              </Field>
              {kind === "smb" && (
                <Field label={t("extern.fDomain")}>
                  {(p) => <input {...p} value={domain} onChange={(e) => setDomain(e.target.value)} />}
                </Field>
              )}
            </div>
            <Field label={t("extern.fPassword")} hint={initial?.has_password ? t("extern.fPasswordKeep") : undefined}>
              {(p) => (
                <input
                  {...p}
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
            {initial?.has_password && (
              <label className="extern-check">
                <input type="checkbox" checked={clearPassword} onChange={(e) => setClearPassword(e.target.checked)} />{" "}
                {t("extern.fClearPassword")}
              </label>
            )}
            {kind === "sftp" && (
              <>
                <Field label={t("extern.fKey")} hint={initial?.has_key ? t("extern.fKeyKeep") : t("extern.fKeyHint")}>
                  {(p) => (
                    <textarea
                      {...p}
                      rows={3}
                      spellCheck={false}
                      value={privateKey}
                      onChange={(e) => setPrivateKey(e.target.value)}
                    />
                  )}
                </Field>
                {initial?.has_key && (
                  <label className="extern-check">
                    <input type="checkbox" checked={clearKey} onChange={(e) => setClearKey(e.target.checked)} />{" "}
                    {t("extern.fClearKey")}
                  </label>
                )}
              </>
            )}
          </>
        )}
        <label className="extern-check">
          <input type="checkbox" checked={readonly} onChange={(e) => setReadonly(e.target.checked)} />{" "}
          {t("extern.fReadonly")}
        </label>
        {initial?.host_key && (
          <div className="extern-hostkey">
            <span className="muted">{t("extern.fHostKey")}:</span> <code>{initial.host_key.slice(0, 60)}…</code>
            <label className="extern-check">
              <input type="checkbox" checked={forgetKey} onChange={(e) => setForgetKey(e.target.checked)} />{" "}
              {t("extern.fForgetHostKey")}
            </label>
          </div>
        )}
        {result?.ok && (
          <p role="status" className="extern-ok">
            {result.text}
          </p>
        )}
        {result && !result.ok && <FailureText f={result.failure} />}
        <p className="row">
          <Button type="submit" variant="primary" busy={busy === "save"} disabled={busy !== null}>
            {t("extern.save")}
          </Button>{" "}
          <Button onClick={() => void test()} busy={busy === "test"} disabled={busy !== null}>
            {t("extern.test")}
          </Button>{" "}
          {!initial && result && !result.ok && (
            <Button variant="ghost" onClick={() => void save(null, true)} disabled={busy !== null}>
              {t("extern.saveUntested")}
            </Button>
          )}{" "}
          <Button variant="ghost" onClick={onClose}>
            {t("extern.cancel")}
          </Button>
        </p>
      </form>
    </Dialog>
  );
}

// -- bladeren -----------------------------------------------------------------------------------------

function joinPath(dir: string, name: string): string {
  return dir === "/" ? `/${name}` : `${dir}/${name}`;
}

function Browse({ id }: { id: string }): JSX.Element {
  const user = useCurrentUser();
  const [conn, setConn] = useState<Connection | null>(null);
  const [path, setPath] = useState("/");
  const [listing, setListing] = useState<Listing | null>(null);
  const [error, setError] = useState<{ e: unknown } | null>(null);
  const [editing, setEditing] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [picker, setPicker] = useState<"to" | "from" | null>(null);
  const [editor, setEditor] = useState<{ name: string; text: string } | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    api.request<Connection[]>("GET", `${API}/connections`).then(
      (all) => setConn(all.find((c) => c.id === id) ?? null),
      () => {},
    );
  }, [id]);

  const load = useCallback(
    (p: string) => {
      setError(null);
      setListing(null);
      setSelected(new Set());
      api.request<Listing>("GET", `${API}/${id}/list?path=${encodeURIComponent(p)}`).then(
        (l) => {
          setListing(l);
          setPath(l.path);
        },
        (e) => setError({ e }),
      );
    },
    [id],
  );
  useEffect(() => load("/"), [load]);

  const readonly = listing?.readonly ?? conn?.readonly ?? false;
  const crumbs = useMemo(() => {
    const parts = path.split("/").filter(Boolean);
    return parts.map((name, i) => ({ name, path: `/${parts.slice(0, i + 1).join("/")}` }));
  }, [path]);

  async function run<T>(label: string, fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(label);
    try {
      return await fn();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      return undefined;
    } finally {
      setBusy(null);
    }
  }

  async function link(name: string, download: boolean): Promise<string> {
    const r = await api.request<{ url: string }>("POST", `${API}/${id}/link`, { path: joinPath(path, name) });
    return download ? `${r.url}&download=1` : r.url;
  }

  async function open(e: Entry): Promise<void> {
    if (e.is_dir) {
      load(joinPath(path, e.name));
      return;
    }
    if (TEXT_EXT.test(e.name)) {
      await editText(e);
      return;
    }
    const url = await run("open", () => link(e.name, false));
    if (url) window.open(url, "_blank", "noopener");
  }

  async function download(e: Entry): Promise<void> {
    const url = await run("download", () => link(e.name, true));
    if (!url) return;
    const a = document.createElement("a");
    a.href = url;
    a.download = e.name;
    document.body.append(a);
    a.click();
    a.remove();
  }

  async function editText(e: Entry): Promise<void> {
    if (e.size > TEXT_MAX) {
      toast(t("extern.tooBig"), { kind: "error" });
      return;
    }
    const text = await run("open", async () => {
      const res = await fetch(await link(e.name, false), { credentials: "same-origin" });
      if (!res.ok) throw new Error(res.statusText);
      return res.text();
    });
    if (text !== undefined) setEditor({ name: e.name, text });
  }

  async function saveText(name: string, text: string): Promise<boolean> {
    const ok = await run("save", () =>
      api.rawRequest(`${API}/${id}/file?path=${encodeURIComponent(joinPath(path, name))}`, {
        method: "PUT",
        body: new Blob([text], { type: "text/plain" }),
      }),
    );
    if (ok) {
      toast(t("extern.saved"));
      load(path);
    }
    return !!ok;
  }

  async function newFolder(): Promise<void> {
    const name = await prompt({ title: t("extern.newFolder"), label: t("extern.newFolderLabel"), confirm: t("extern.newFolder") });
    if (!name) return;
    const ok = await run("mkdir", () => api.request("POST", `${API}/${id}/mkdir`, { path: joinPath(path, name) }));
    if (ok !== undefined) load(path);
  }

  async function newFile(): Promise<void> {
    const name = await prompt({
      title: t("extern.newFile"),
      label: t("extern.newFileLabel"),
      initial: ".txt",
      confirm: t("extern.newFile"),
    });
    if (!name) return;
    if (await saveText(name, "")) setEditor({ name, text: "" });
  }

  async function upload(ev: ChangeEvent<HTMLInputElement>): Promise<void> {
    const files = [...(ev.target.files ?? [])];
    ev.target.value = "";
    let n = 0;
    for (const f of files) {
      const ok = await run(t("extern.uploading", { name: f.name }), () =>
        api.rawRequest(`${API}/${id}/file?path=${encodeURIComponent(joinPath(path, f.name))}`, {
          method: "PUT",
          body: f,
        }),
      );
      if (ok) n++;
    }
    if (n) toast(t("extern.uploaded", { count: n, n }));
    load(path);
  }

  async function rename(e: Entry): Promise<void> {
    const name = await prompt({
      title: t("extern.rename"),
      label: t("extern.renameLabel"),
      initial: e.name,
      confirm: t("extern.rename"),
      selectBaseName: !e.is_dir,
    });
    if (!name || name === e.name) return;
    const ok = await run("rename", () =>
      api.request("POST", `${API}/${id}/rename`, { path: joinPath(path, e.name), to: joinPath(path, name) }),
    );
    if (ok !== undefined) load(path);
  }

  async function removeSelected(names: string[]): Promise<void> {
    const ok = await confirm({
      title: t("extern.deleteTitle", { count: names.length, n: names.length }),
      message: t("extern.deleteText"),
      confirm: t("extern.delete"),
      danger: true,
    });
    if (!ok) return;
    const done = await run("delete", () =>
      api.request("POST", `${API}/${id}/delete`, { paths: names.map((n) => joinPath(path, n)) }),
    );
    if (done !== undefined) load(path);
  }

  async function toFiles(folderId: string, names: string[]): Promise<void> {
    setPicker(null);
    const r = await run("copy", () =>
      api.request<{ copied: number }>("POST", `${API}/${id}/to-files`, {
        paths: names.map((n) => joinPath(path, n)),
        folder_id: folderId,
      }),
    );
    if (r) toast(t("extern.toFilesDone", { count: r.copied, n: r.copied }));
  }

  async function fromFiles(nodeId: string): Promise<void> {
    setPicker(null);
    const r = await run("copy", () =>
      api.request<{ copied: number }>("POST", `${API}/${id}/from-files`, { node_ids: [nodeId], path }),
    );
    if (r) {
      toast(t("extern.fromFilesDone", { count: r.copied, n: r.copied }));
      load(path);
    }
  }

  function toggle(name: string): void {
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  const names = [...selected];
  const entries = listing?.entries ?? [];
  return (
    <section className="extern-browse">
      <nav className="extern-crumbs" aria-label={conn?.name ?? t("extern.title")}>
        <Link to="/extern">{t("extern.back")}</Link>
        <span aria-hidden="true"> / </span>
        <button type="button" className="link" onClick={() => load("/")}>
          {conn?.name ?? t("extern.root")}
        </button>
        {crumbs.map((c) => (
          <span key={c.path}>
            <span aria-hidden="true"> / </span>
            <button type="button" className="link" onClick={() => load(c.path)}>
              {c.name}
            </button>
          </span>
        ))}
      </nav>
      <div className="extern-toolbar">
        {!readonly && (
          <>
            <Button icon="upload" onClick={() => fileInput.current?.click()} disabled={!listing}>
              {t("extern.upload")}
            </Button>
            <input ref={fileInput} type="file" multiple hidden onChange={(e) => void upload(e)} />
            <Button icon="folder" onClick={() => void newFolder()} disabled={!listing}>
              {t("extern.newFolder")}
            </Button>
            <Button icon="document" onClick={() => void newFile()} disabled={!listing}>
              {t("extern.newFile")}
            </Button>
            <Button icon="download" onClick={() => setPicker("from")} disabled={!listing}>
              {t("extern.fromFiles")}
            </Button>
          </>
        )}
        {names.length > 0 && (
          <>
            <span className="muted">{t("extern.selected", { count: names.length, n: names.length })}</span>
            <Button icon="copy" onClick={() => setPicker("to")}>
              {t("extern.toFiles")}
            </Button>
            {!readonly && (
              <Button icon="trash" variant="danger" onClick={() => void removeSelected(names)}>
                {t("extern.delete")}
              </Button>
            )}
          </>
        )}
        {busy && (
          <span className="extern-busy" role="status">
            <Spinner inline /> {busy.length > 10 ? busy : ""}
          </span>
        )}
      </div>
      {readonly && <p className="muted">{t("extern.readonlyNote")}</p>}
      {error && (
        <>
          <FailureText f={failure(error.e, conn?.kind)} />
          {conn && (
            <p>
              <Button icon="settings" onClick={() => setEditing(true)}>
                {t("extern.edit")}
              </Button>
            </p>
          )}
        </>
      )}
      {editing && conn && (
        <ConnectionForm
          initial={conn}
          onClose={() => setEditing(false)}
          onSaved={(c) => {
            setEditing(false);
            setConn(c);
            load("/");
          }}
        />
      )}
      {!listing && !error && <Spinner />}
      {listing && entries.length === 0 && <p className="muted">{t("extern.empty")}</p>}
      {listing && entries.length > 0 && (
        <table className="table extern-table">
          <thead>
            <tr>
              <th scope="col" className="extern-sel">
                <input
                  type="checkbox"
                  aria-label={t("extern.selectAll")}
                  checked={selected.size === entries.length}
                  onChange={(e) => setSelected(e.target.checked ? new Set(entries.map((x) => x.name)) : new Set())}
                />
              </th>
              <th scope="col">{t("extern.colName")}</th>
              <th scope="col">{t("extern.colSize")}</th>
              <th scope="col">{t("extern.colModified")}</th>
              <th scope="col">
                <span className="sr-only">…</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <tr key={e.name} className={selected.has(e.name) ? "selected" : undefined}>
                <td className="extern-sel">
                  <input
                    type="checkbox"
                    aria-label={t("extern.select", { name: e.name })}
                    checked={selected.has(e.name)}
                    onChange={() => toggle(e.name)}
                  />
                </td>
                <td>
                  <button type="button" className="link extern-name" onClick={() => void open(e)}>
                    <Icon name={iconOf(e)} size={20} /> {e.name}
                  </button>
                </td>
                <td>{e.is_dir ? "" : fmt.bytes(e.size)}</td>
                <td>{e.mtime ? fmt.dateTime(e.mtime) : ""}</td>
                <td className="extern-actions">
                  {!e.is_dir && (
                    <Button variant="ghost" icon="download" onClick={() => void download(e)} aria-label={t("extern.download")} />
                  )}
                  {!e.is_dir && TEXT_EXT.test(e.name) && !readonly && (
                    <Button variant="ghost" icon="rename" onClick={() => void editText(e)} aria-label={t("extern.editText")} />
                  )}
                  {!readonly && (
                    <Button variant="ghost" icon="move" onClick={() => void rename(e)} aria-label={t("extern.rename")} />
                  )}
                  <Button variant="ghost" icon="copy" onClick={() => {
                      setSelected(new Set([e.name]));
                      setPicker("to");
                    }} aria-label={t("extern.toFiles")} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {listing?.truncated && <p className="muted">{t("extern.truncated")}</p>}
      {picker === "to" && (
        <FolderPicker
          title={t("extern.toFilesPick")}
          action={t("extern.toFiles")}
          startId={user?.root_id ?? null}
          onPick={(folderId) => void toFiles(folderId, [...selected])}
          onClose={() => setPicker(null)}
        />
      )}
      {picker === "from" && (
        <FolderPicker
          title={t("extern.fromFilesPick")}
          action={t("extern.fromFiles")}
          startId={user?.root_id ?? null}
          onPick={(folderId) => void fromFiles(folderId)}
          onPickFile={(f) => void fromFiles(f.id)}
          onClose={() => setPicker(null)}
        />
      )}
      {editor && (
        <TextEditor
          name={editor.name}
          text={editor.text}
          readonly={readonly}
          onSave={(text) => saveText(editor.name, text)}
          onClose={() => setEditor(null)}
        />
      )}
    </section>
  );
}

function TextEditor({
  name,
  text,
  readonly,
  onSave,
  onClose,
}: {
  name: string;
  text: string;
  readonly: boolean;
  onSave(text: string): Promise<boolean>;
  onClose(): void;
}): JSX.Element {
  const [value, setValue] = useState(text);
  const [saving, setSaving] = useState(false);
  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setSaving(true);
    const ok = await onSave(value);
    setSaving(false);
    if (ok) onClose();
  }
  return (
    <Dialog title={t("extern.editorTitle", { name })} onClose={onClose} size="l">
      <form onSubmit={(e) => void save(e)} className="extern-editor">
        <textarea
          value={value}
          readOnly={readonly}
          spellCheck={false}
          onChange={(e) => setValue(e.target.value)}
          aria-label={name}
          data-autofocus
        />
        <p className="row">
          {!readonly && (
            <Button type="submit" variant="primary" busy={saving}>
              {t("extern.save")}
            </Button>
          )}{" "}
          <Button variant="ghost" onClick={onClose}>
            {t("extern.cancel")}
          </Button>
        </p>
      </form>
    </Dialog>
  );
}
