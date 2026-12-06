// Vertalen (LibreTranslate-achtig): tekst, en bestanden (txt, md, srt, vtt) met behoud van de vorm.
// Het platform doet de pagina en de bestanden; het vertalen zelf gaat via de motor die een
// beheerder instelt (app/routers/translate.py).

import { type JSX, useEffect, useMemo, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { Field } from "../../ui/Field";
import { toast } from "../../ui/toast";
import { Spinner } from "../../ui/Spinner";
import { CopyButton, downloadBlob, FileButton, Pick, Row, TextBox } from "../parts";

interface Lang {
  code: string;
  name: string;
  targets: string[];
}

interface Config {
  configured: boolean;
  can_edit: boolean;
  languages: Lang[];
  error: string | null;
  url: string | null;
  has_key: boolean;
  local?: { ready: boolean; pairs: string[]; state: string; error: string } | null;
}

function LocalState({ local }: { local: NonNullable<Config["local"]> }): JSX.Element {
  const text = local.ready
    ? t("tools.translate.localReady", { pairs: local.pairs.join(", ") })
    : local.state === "fout"
      ? t("tools.translate.localError", { error: local.error })
      : local.state === "bezig"
        ? t("tools.translate.localBusy")
        : t("tools.translate.localWait");
  return <p className="muted">{text}</p>;
}

const API = "/api/v1/tools/translate";
const LAST = "tools.translate.target";

function remembered(): string {
  try {
    return localStorage.getItem(LAST) ?? "en";
  } catch {
    return "en";
  }
}

function remember(code: string): void {
  try {
    localStorage.setItem(LAST, code);
  } catch {
    // privévenster: dan niet onthouden
  }
}

function fileName(res: Response, fallback: string): string {
  const star = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") ?? "");
  return star ? decodeURIComponent(star[1]) : fallback;
}

function Settings({ config, onClose, onSaved }: { config: Config; onClose(): void; onSaved(c: Config): void }): JSX.Element {
  const [url, setUrl] = useState(config.url ?? "");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.request<Config>("PUT", `${API}/config`, { url: url.trim(), key: key.trim(), keep_key: !key.trim() }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title={t("tools.translate.settings")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} onClick={() => void save()}>
            {t("tools.shortcuts.save")}
          </Button>
        </>
      }
    >
      <p className="muted">{t("tools.translate.settingsHint")}</p>
      {config.local && (
        <>
          <LocalState local={config.local} />
          <p className="muted">{t("tools.translate.localHint")}</p>
        </>
      )}
      <Field label={t("tools.translate.url")} hint={t("tools.translate.urlHint")}>
        {(c) => <input {...c} type="url" value={url} onChange={(e) => setUrl(e.target.value)} />}
      </Field>
      <Field label={t("tools.translate.key")} hint={config.has_key ? t("tools.translate.keyKept") : t("tools.translate.keyHint")}>
        {(c) => <input {...c} type="password" value={key} autoComplete="off" onChange={(e) => setKey(e.target.value)} />}
      </Field>
      {error && <p role="alert">{error}</p>}
    </Dialog>
  );
}

export function Translate(): JSX.Element {
  const { query } = useLocation();
  const fileId = query.get("id");
  const [config, setConfig] = useState<Config | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [source, setSource] = useState("auto");
  const [target, setTarget] = useState(remembered);
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [detected, setDetected] = useState<string | null>(null);
  const [busy, setBusy] = useState<"text" | "file" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cloudFile, setCloudFile] = useState<FileNode | null>(null);
  const [saved, setSaved] = useState<FileNode | null>(null);

  useEffect(() => {
    api.request<Config>("GET", `${API}/config`).then(setConfig, (e) => setLoadError(errorText(e)));
  }, []);

  useEffect(() => {
    setCloudFile(null);
    if (!fileId) return;
    api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(fileId)}`).then(setCloudFile, () => undefined);
  }, [fileId]);

  const langs = config?.languages ?? [];
  const nameOf = useMemo(() => new Map(langs.map((l) => [l.code, l.name])), [langs]);
  const targets = useMemo(() => {
    if (source === "auto") return langs;
    const allowed = new Set(langs.find((l) => l.code === source)?.targets ?? langs.map((l) => l.code));
    return langs.filter((l) => l.code !== source && allowed.has(l.code));
  }, [langs, source]);

  function pickTarget(code: string): void {
    setTarget(code);
    remember(code);
  }

  async function translateText(): Promise<void> {
    if (!input.trim()) return;
    setBusy("text");
    setError(null);
    try {
      const r = await api.request<{ text: string; detected: string | null }>("POST", API, { text: input, source, target });
      setOutput(r.text);
      setDetected(r.detected);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function translateFile(file: File | null, save: boolean): Promise<void> {
    setBusy(save ? "save" : "file");
    setError(null);
    setSaved(null);
    const form = new FormData();
    if (file) form.append("file", file);
    else if (cloudFile) form.append("id", cloudFile.id);
    form.append("source", source);
    form.append("target", target);
    form.append("save", save ? "true" : "false");
    try {
      const res = await api.rawRequest(`${API}/file`, { method: "POST", body: form });
      if (!res.ok) {
        const message = errorText(errorFromBody(res.status, await res.json().catch(() => null)));
        setError(message);
        toast(message, { kind: "error" });
        return;
      }
      if (save) {
        const node = (await res.json()) as FileNode;
        setSaved(node);
        toast(t("tools.translate.savedAs", { name: node.name }));
      }
      else downloadBlob(await res.blob(), fileName(res, `vertaald.${target}.txt`));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  if (loadError) return <p role="alert">{loadError}</p>;
  if (!config) return <Spinner />;

  const settingsButton = config.can_edit && (
    <Button variant="ghost" icon="settings" onClick={() => setEditing(true)}>
      {t("tools.translate.settings")}
    </Button>
  );
  const dialog = editing && (
    <Settings
      config={config}
      onClose={() => setEditing(false)}
      onSaved={(c) => {
        setConfig(c);
        setEditing(false);
      }}
    />
  );

  if (!config.configured || config.error) {
    return (
      <>
        <p role={config.error ? "alert" : undefined}>
          {config.error
            ? t("tools.translate.unreachable")
            : config.can_edit
              ? t("tools.translate.offAdmin")
              : t("tools.translate.off")}
        </p>
        {config.local && <LocalState local={config.local} />}
        <Row>{settingsButton}</Row>
        {dialog}
      </>
    );
  }

  return (
    <>
      <Row>
        <Pick
          label={t("tools.translate.from")}
          value={source}
          options={[["auto", t("tools.translate.auto")] as const, ...langs.map((l) => [l.code, l.name] as const)]}
          onChange={setSource}
        />
        <Button
          variant="ghost"
          icon="rotate"
          disabled={source === "auto"}
          onClick={() => {
            const s = source;
            setSource(target);
            pickTarget(s);
            setInput(output);
            setOutput(input);
          }}
        >
          {t("tools.swap")}
        </Button>
        <Pick label={t("tools.translate.to")} value={target} options={targets.map((l) => [l.code, l.name] as const)} onChange={pickTarget} />
        {settingsButton}
      </Row>
      <div className="tools-two">
        <TextBox label={t("tools.input")} value={input} onChange={setInput} rows={10} mono={false} />
        <div className="tools-box">
          <div className="tools-box-head">
            <span>{t("tools.translate.result")}</span>
            <CopyButton text={output} />
          </div>
          <textarea className="tools-translate-out" rows={10} value={output} readOnly aria-label={t("tools.translate.result")} />
        </div>
      </div>
      <Row>
        <Button variant="primary" busy={busy === "text"} disabled={!input.trim() || !target || busy !== null} onClick={() => void translateText()}>
          {t("tools.translate.go")}
        </Button>
        {detected && source === "auto" && <span className="muted">{t("tools.translate.detected", { lang: nameOf.get(detected) ?? detected })}</span>}
        <span className="muted">{t("tools.translate.count", { n: input.length, max: 20000 })}</span>
      </Row>

      <h3>{t("tools.translate.fileTitle")}</h3>
      <p className="muted">{t("tools.translate.fileHint")}</p>
      {cloudFile && (
        <Row>
          <span>
            <strong>{cloudFile.name}</strong> <span className="muted">· {t("tools.pdf.fromFiles")}</span>
          </span>
          <Button icon="folder" busy={busy === "save"} disabled={busy !== null || !target} onClick={() => void translateFile(null, true)}>
            {t("tools.pdf.save")}
          </Button>
          <Button icon="download" busy={busy === "file"} disabled={busy !== null || !target} onClick={() => void translateFile(null, false)}>
            {t("tools.pdf.download")}
          </Button>
        </Row>
      )}
      <Row>
        <FileButton label={t("tools.chooseFile")} accept=".txt,.md,.srt,.vtt,.docx,.odt,.pdf,text/plain,application/pdf" onFile={(f) => void translateFile(f, false)} />
        {busy === "file" && <Spinner inline />}
      </Row>
      {(busy === "save" || busy === "file") && (
        <p role="status" className="muted">
          <Spinner inline /> {t("tools.translate.working")}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {saved && (
        <p>
          {t("tools.translate.saved")} <Link to={nodeHref(saved)}>{saved.name}</Link>
        </p>
      )}
      {dialog}
    </>
  );
}
