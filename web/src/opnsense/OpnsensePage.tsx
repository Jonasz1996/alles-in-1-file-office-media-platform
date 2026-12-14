// /opnsense (plugin opnsense, docs/opnsense.md; Jonas 7-12 "export nemen van config en importeren
// opnsense"): de config van de firewall met versies. Alleen voor beheerders. Bovenaan de
// verbinding (of hoe je die instelt), dan de versies met per versie downloaden, vergelijken,
// terugzetten, vastzetten, een notitie, naar Bestanden en verwijderen.
import { type FormEvent, type JSX, useCallback, useEffect, useRef, useState } from "react";
import type { FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm, prompt } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { MenuButton } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  backupNow,
  changeVersion,
  type Diff,
  download,
  getDiff,
  getStatus,
  importFile,
  importNode,
  lineKind,
  listVersions,
  removeVersion,
  type RestoreOptions,
  restore,
  restoreOptions,
  type Status,
  type Taken,
  testConnection,
  toFiles,
  type Version,
} from "./api";
import "./opnsense.css";
import { ToolsTabs } from "../tools/ToolsTabs";

type Open =
  | { kind: "import" }
  | { kind: "encrypt"; v: Version }
  | { kind: "files"; v: Version }
  | { kind: "diff"; v: Version }
  | { kind: "restore"; v: Version }
  | null;

const when = (v: Version) => fmt.dateTime(v.revision_at ?? v.created_at);

export default function OpnsensePage(): JSX.Element {
  const [status, setStatus] = useState<Status | null>(null);
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"backup" | "test" | null>(null);
  const [open, setOpen] = useState<Open>(null);

  const reload = useCallback(async () => {
    try {
      const [s, v] = await Promise.all([getStatus(), listVersions()]);
      setStatus(s);
      setVersions(v.items);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const take = async () => {
    setBusy("backup");
    try {
      const r = await backupNow();
      toast(t(r.new ? "opnsense.status.backupNew" : "opnsense.status.backupSame"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
      void reload();
    }
  };

  const test = async () => {
    setBusy("test");
    try {
      await testConnection();
      toast(t("opnsense.status.testOk"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  };

  const imported = (r: Taken) => {
    setOpen(null);
    toast(t(r.new ? "opnsense.importer.done" : "opnsense.importer.same"), { kind: "ok" });
    void reload();
  };

  return (
    <main className="opn-page">
      <PageTitle>{t("opnsense.title")}</PageTitle>
      <ToolsTabs current="opnsense" />
      <p className="muted opn-intro">{t("opnsense.intro")}</p>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {!status && !error && <Spinner />}
      {status && !status.configured && <Setup />}
      {status?.configured && (
        <section className="opn-card" aria-labelledby="opn-status">
          <h2 id="opn-status">{t("opnsense.status.title")}</h2>
          <dl className="opn-facts">
            <dt>{t("opnsense.status.url")}</dt>
            <dd>
              {status.url}
              {!status.verify_tls && status.url.startsWith("https:") && (
                <span className="muted"> ({t("opnsense.status.tlsOff")})</span>
              )}
            </dd>
            {status.hostname && (
              <>
                <dt>{t("opnsense.status.host")}</dt>
                <dd>{status.hostname}</dd>
              </>
            )}
            <dt>{t("opnsense.status.lastOk")}</dt>
            <dd>{status.last_ok_at ? fmt.dateTime(status.last_ok_at) : t("opnsense.status.never")}</dd>
            <dt>{t("opnsense.status.next")}</dt>
            <dd>
              {status.interval_hours
                ? `${status.next_run_at ? fmt.dateTime(status.next_run_at) : "…"} (${t("opnsense.status.every", { n: status.interval_hours })})`
                : t("opnsense.status.manualOnly")}
              <span className="muted"> · {t("opnsense.status.keep", { n: status.keep })}</span>
            </dd>
          </dl>
          {status.last_error && (
            <p className="opn-failed" role="status">
              {t("opnsense.status.failed", { error: status.last_error })}
            </p>
          )}
          <div className="opn-row">
            <Button variant="primary" icon="download" busy={busy === "backup"} onClick={() => void take()}>
              {t("opnsense.status.backupNow")}
            </Button>
            <Button busy={busy === "test"} onClick={() => void test()}>
              {t("opnsense.status.test")}
            </Button>
            <Link to="/beheer/plugins">{t("opnsense.status.settings")}</Link>
          </div>
        </section>
      )}

      <section className="opn-versions" aria-labelledby="opn-versions">
        <div className="opn-head">
          <h2 id="opn-versions">
            {t("opnsense.versions.title")}
            {versions && versions.length > 0 && (
              <span className="muted"> · {t("opnsense.versions.count", { n: versions.length })}</span>
            )}
          </h2>
          <Button icon="upload" onClick={() => setOpen({ kind: "import" })}>
            {t("opnsense.importer.open")}
          </Button>
        </div>
        {versions && versions.length === 0 && <p className="muted">{t("opnsense.versions.empty")}</p>}
        {versions && versions.length > 0 && (
          <ul className="opn-list">
            {versions.map((v) => (
              <VersionRow key={v.id} v={v} onOpen={setOpen} onChanged={reload} />
            ))}
          </ul>
        )}
      </section>

      {open?.kind === "import" && <ImportDialog onClose={() => setOpen(null)} onDone={imported} />}
      {(open?.kind === "encrypt" || open?.kind === "files") && (
        <SecretDialog v={open.v} files={open.kind === "files"} onClose={() => setOpen(null)} />
      )}
      {open?.kind === "diff" && <DiffDialog v={open.v} onClose={() => setOpen(null)} />}
      {open?.kind === "restore" && (
        <RestoreDialog
          v={open.v}
          onClose={() => setOpen(null)}
          onDone={() => {
            setOpen(null);
            void reload();
          }}
        />
      )}
    </main>
  );
}

function Setup(): JSX.Element {
  return (
    <section className="opn-card" aria-labelledby="opn-setup">
      <h2 id="opn-setup">{t("opnsense.setup.title")}</h2>
      <ol className="opn-steps">
        <li>{t("opnsense.setup.step1")}</li>
        <li>{t("opnsense.setup.step2")}</li>
        <li>{t("opnsense.setup.step3")}</li>
      </ol>
      <div className="opn-row">
        <Link className="btn primary" to="/beheer/plugins">
          {t("opnsense.setup.settings")}
        </Link>
      </div>
    </section>
  );
}

function VersionRow({ v, onOpen, onChanged }: { v: Version; onOpen(o: Open): void; onChanged(): Promise<void> }): JSX.Element {
  const run = async (work: () => Promise<unknown>, done?: string) => {
    try {
      await work();
      if (done) toast(done, { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      void onChanged();
    }
  };

  const note = async () => {
    const text = await prompt({
      title: t("opnsense.versions.noteTitle"),
      label: t("opnsense.versions.noteLabel"),
      initial: v.note,
      confirm: t("common.save"),
    });
    if (text !== null) await run(() => changeVersion(v.id, { note: text }));
  };

  const remove = async () => {
    const ok = await confirm({
      title: t("opnsense.versions.removeTitle"),
      message: t("opnsense.versions.removeBody", { when: when(v) }),
      confirm: t("opnsense.versions.removeGo"),
      danger: true,
    });
    if (ok) await run(() => removeVersion(v.id), t("opnsense.versions.removed"));
  };

  return (
    <li className="opn-item">
      <div className="opn-item-main">
        <div className="opn-item-title">
          <strong>{fmt.dateTime(v.created_at)}</strong>
          <span className={`opn-badge ${v.source}`}>{t(`opnsense.versions.source.${v.source}`)}</span>
          {v.pinned && <span className="opn-badge pinned">{t("opnsense.versions.pinned")}</span>}
        </div>
        <div className="muted">
          {v.hostname && <span>{v.hostname} · </span>}
          {v.revision_at && <span>{t("opnsense.versions.changed", { when: fmt.dateTime(v.revision_at) })}</span>}
          {v.revision_user && <span> {t("opnsense.versions.by", { user: v.revision_user })}</span>}
          <span> · {fmt.bytes(v.size)}</span>
        </div>
        {v.revision_desc && <div className="opn-desc">{v.revision_desc}</div>}
        {v.note && <div className="opn-note">{v.note}</div>}
      </div>
      <div className="opn-item-actions">
        <Button icon="download" onClick={() => void run(() => download(v.id))}>
          {t("opnsense.versions.download")}
        </Button>
        <MenuButton
          label={t("opnsense.versions.menu", { when: fmt.dateTime(v.created_at) })}
          icon="more"
          items={[
            { id: "diff", label: t("opnsense.versions.compare"), icon: "history", onSelect: () => onOpen({ kind: "diff", v }) },
            { id: "restore", label: t("opnsense.versions.restore"), icon: "restore", onSelect: () => onOpen({ kind: "restore", v }) },
            {
              id: "encrypt",
              label: t("opnsense.versions.downloadEncrypted"),
              icon: "shield",
              separatorBefore: true,
              onSelect: () => onOpen({ kind: "encrypt", v }),
            },
            { id: "files", label: t("opnsense.versions.toFiles"), icon: "folder", onSelect: () => onOpen({ kind: "files", v }) },
            {
              id: "pin",
              label: t(v.pinned ? "opnsense.versions.unpin" : "opnsense.versions.pin"),
              icon: "star",
              separatorBefore: true,
              onSelect: () => void run(() => changeVersion(v.id, { pinned: !v.pinned })),
            },
            { id: "note", label: t("opnsense.versions.note"), icon: "comment", onSelect: () => void note() },
            { id: "remove", label: t("opnsense.versions.remove"), icon: "trash", danger: true, onSelect: () => void remove() },
          ]}
        />
      </div>
    </li>
  );
}

function ImportDialog({ onClose, onDone }: { onClose(): void; onDone(r: Taken): void }): JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [node, setNode] = useState<FileNode | null>(null);
  const [picking, setPicking] = useState(false);
  const [password, setPassword] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const go = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!file && !node) return;
    setBusy(true);
    setError(null);
    try {
      onDone(node ? await importNode(node.id, password, note) : await importFile(file as File, password, note));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const chosen = file?.name ?? node?.name;
  return (
    <Dialog
      title={t("opnsense.importer.title")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={!chosen} onClick={() => void go()}>
            {t("opnsense.importer.go")}
          </Button>
        </>
      }
    >
      <form className="opn-form" onSubmit={(e) => void go(e)}>
        <p className="muted">{t("opnsense.importer.hint")}</p>
        <div className="opn-row">
          <Button icon="upload" onClick={() => input.current?.click()}>
            {t("opnsense.importer.fromPc")}
          </Button>
          <Button icon="folder" onClick={() => setPicking(true)}>
            {t("opnsense.importer.fromFiles")}
          </Button>
          <input
            ref={input}
            type="file"
            hidden
            aria-label={t("opnsense.importer.fromPc")}
            accept=".xml,text/xml,application/xml"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setNode(null);
            }}
          />
        </div>
        {chosen && <p>{t("opnsense.importer.chosen", { name: chosen })}</p>}
        <Field label={t("opnsense.importer.password")} hint={t("opnsense.importer.passwordHint")}>
          {(c) => (
            <input {...c} type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
        </Field>
        <Field label={t("opnsense.importer.note")}>
          {(c) => <input {...c} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />}
        </Field>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </form>
      {picking && (
        <FolderPicker
          title={t("opnsense.importer.pickTitle")}
          action={t("opnsense.importer.pick")}
          startId={null}
          onPick={() => {}}
          onPickFile={(f) => {
            setPicking(false);
            setNode(f);
            setFile(null);
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </Dialog>
  );
}

function SecretDialog({ v, files, onClose }: { v: Version; files: boolean; onClose(): void }): JSX.Element {
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const mismatch = password !== repeat && repeat.length > 0;
  const ready = files ? password === repeat : password.length > 0 && password === repeat;

  const go = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!ready) return;
    setBusy(true);
    try {
      if (files) {
        await toFiles(v.id, password);
        toast(t("opnsense.versions.savedToFiles"), { kind: "ok" });
      } else {
        await download(v.id, password);
      }
      onClose();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={t(files ? "opnsense.secret.filesTitle" : "opnsense.secret.downloadTitle")}
      onClose={onClose}
      size="s"
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={!ready} onClick={() => void go()}>
            {t(files ? "opnsense.secret.save" : "opnsense.secret.download")}
          </Button>
        </>
      }
    >
      <form className="opn-form" onSubmit={(e) => void go(e)}>
        <p className="muted">{t(files ? "opnsense.secret.filesHint" : "opnsense.secret.downloadHint")}</p>
        <Field label={t(files ? "opnsense.secret.passwordOptional" : "opnsense.secret.password")}>
          {(c) => (
            <input
              {...c}
              type="password"
              autoComplete="new-password"
              data-autofocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("opnsense.secret.repeat")} error={mismatch ? t("opnsense.secret.mismatch") : null}>
          {(c) => (
            <input {...c} type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />
          )}
        </Field>
      </form>
    </Dialog>
  );
}

function DiffDialog({ v, onClose }: { v: Version; onClose(): void }): JSX.Element {
  const [diff, setDiff] = useState<Diff | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getDiff(v.id).then(setDiff, (e) => setError(errorText(e)));
  }, [v.id]);

  return (
    <Dialog title={t("opnsense.diff.title")} onClose={onClose} size="l">
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {!diff && !error && <Spinner />}
      {diff && !diff.from && <p>{t("opnsense.diff.first")}</p>}
      {diff?.from && (
        <>
          <p>
            {t("opnsense.diff.between", { from: when(diff.from), to: when(diff.to) })}
            {" · "}
            <span className="opn-add">{t("opnsense.diff.added", { n: diff.added })}</span>
            {", "}
            <span className="opn-del">{t("opnsense.diff.removed", { n: diff.removed })}</span>
          </p>
          {diff.lines.length === 0 ? (
            <p>{t("opnsense.diff.none")}</p>
          ) : (
            <pre className="opn-diff" tabIndex={0}>
              {diff.lines.map((line, i) => (
                <span key={i} className={`opn-line ${lineKind(line)}`}>
                  {line}
                  {"\n"}
                </span>
              ))}
            </pre>
          )}
          {diff.cut && <p className="muted">{t("opnsense.diff.cut")}</p>}
        </>
      )}
    </Dialog>
  );
}

function RestoreDialog({ v, onClose, onDone }: { v: Version; onClose(): void; onDone(): void }): JSX.Element {
  const [options, setOptions] = useState<RestoreOptions | null>(null);
  const [method, setMethod] = useState<"api" | "login">("login");
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("root");
  const [password, setPassword] = useState("");
  const [reboot, setReboot] = useState(true);
  const [keepConsole, setKeepConsole] = useState(true);
  const [verify, setVerify] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    restoreOptions(v.id).then(
      (o) => {
        setOptions(o);
        setUrl(o.url);
        setVerify(o.verify_tls);
        setMethod(o.api.possible ? "api" : "login");
      },
      (e) => setError(errorText(e)),
    );
  }, [v.id]);

  const ready = method === "api" ? !!options?.api.possible : !!(url && username && password);

  const go = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      const body =
        method === "api"
          ? { method, reboot, keep_console: keepConsole }
          : { method, reboot, keep_console: keepConsole, url, username, password, verify_tls: verify };
      const r = await restore(v.id, body);
      toast(`${t("opnsense.restore.done")}: ${r.message}`, { kind: "ok", timeoutMs: 0 });
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const apiReason = options?.api.possible
    ? null
    : options?.api.code === "opnsense_not_configured"
      ? t("opnsense.restore.apiNotConfigured")
      : (options?.api.reason ?? "");

  return (
    <Dialog
      title={t("opnsense.restore.title")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="danger" busy={busy} disabled={!ready || !options} onClick={() => void go()}>
            {t("opnsense.restore.go")}
          </Button>
        </>
      }
    >
      <form className="opn-form" onSubmit={(e) => void go(e)}>
        <p>
          <strong>{t("opnsense.restore.what", { when: when(v), host: v.hostname || "OPNsense" })}</strong>
        </p>
        <p className="opn-warning" role="note">
          {t("opnsense.restore.warning")}
        </p>
        {!options && !error && (
          <p className="muted">
            <Spinner inline /> {t("opnsense.restore.checking")}
          </p>
        )}
        {options && (
          <fieldset className="opn-methods">
            <label className={options.api.possible ? "" : "disabled"}>
              <input
                type="radio"
                name="opn-method"
                checked={method === "api"}
                disabled={!options.api.possible}
                onChange={() => setMethod("api")}
              />
              <span>
                <strong>{t("opnsense.restore.api")}</strong>
                <small className="muted">
                  {options.api.possible
                    ? t("opnsense.restore.apiHint")
                    : t("opnsense.restore.apiNot", { reason: apiReason ?? "" })}
                </small>
              </span>
            </label>
            <label>
              <input type="radio" name="opn-method" checked={method === "login"} onChange={() => setMethod("login")} />
              <span>
                <strong>{t("opnsense.restore.login")}</strong>
                <small className="muted">{t("opnsense.restore.loginHint")}</small>
              </span>
            </label>
          </fieldset>
        )}
        {options && method === "login" && (
          <div className="opn-login">
            <Field label={t("opnsense.restore.url")}>
              {(c) => (
                <input {...c} type="url" placeholder={t("opnsense.restore.urlExample")} value={url} onChange={(e) => setUrl(e.target.value)} />
              )}
            </Field>
            <Field label={t("opnsense.restore.username")}>
              {(c) => <input {...c} autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />}
            </Field>
            <Field label={t("opnsense.restore.password")} hint={t("opnsense.restore.passwordHint")}>
              {(c) => (
                <input {...c} type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
              )}
            </Field>
            <label className="opn-check">
              <input type="checkbox" checked={keepConsole} onChange={(e) => setKeepConsole(e.target.checked)} />
              {t("opnsense.restore.console")}
            </label>
            {url.startsWith("https:") && (
              <label className="opn-check">
                <input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} />
                {t("opnsense.restore.verify")}
              </label>
            )}
          </div>
        )}
        {options && (
          <label className="opn-check">
            <input type="checkbox" checked={reboot} onChange={(e) => setReboot(e.target.checked)} />
            {t("opnsense.restore.reboot")}
          </label>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Dialog>
  );
}
