// Video monteren (Tools): de video-editor in een iframe, met de berichten van bridge.ts naar
// Bestanden. Openen vanuit Bestanden (rechtsklik op een video of .fcproj) geeft ?ids=<id>; de
// knop Openen en de eigen Openen-knop van de editor vragen: van je pc of uit Bestanden, en een
// export (download) vraagt waarheen (craft/Hostless).
import { EditorHint } from "../EditorHint";
import { type JSX, useEffect, useRef, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { useHostless } from "../craft/Hostless";
import { injectFile } from "../craft/hostless";
import { type Doc, EDITOR_URL, MAX_FILE_BYTES, MAX_OPEN_BYTES, PROJECT_FILE, parseMessage, SaveTarget } from "./bridge";
import { deps } from "./store";

export function VideoEditor(): JSX.Element {
  const { query } = useLocation();
  const id = (query.get("ids") ?? "").split(",")[0] || null;
  const frame = useRef<HTMLIFrameElement>(null);
  const target = useRef<SaveTarget | null>(null);
  const [missing, setMissing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [file, setFile] = useState<FileNode | null>(null);
  const hostless = useHostless(frame, true);

  // De knop Openen: een project (.fcproj) uit Bestanden wordt ook waar opgeslagen wordt
  async function openFile() {
    const picked = await hostless.choose();
    const win = frame.current?.contentWindow;
    if (!picked || !win) return;
    try {
      if (picked.file.size > MAX_FILE_BYTES) throw new Error(t("tools.video.tooBig"));
      const node = picked.node;
      if (node) {
        const folder = node.parent_id ?? (await api.root()).folder.id;
        const doc: Doc | null = PROJECT_FILE.test(node.name) ? { id: node.id, name: node.name, etag: node.etag } : null;
        target.current = new SaveTarget(folder, doc);
      }
      // Groot: als bestand (zoals van je pc), niet als bericht
      if (picked.file.size > MAX_OPEN_BYTES) {
        injectFile(win as Window & typeof globalThis, picked.file);
        return;
      }
      const bytes = await picked.file.arrayBuffer();
      win.postMessage({ type: "filmcraft:open", name: picked.file.name, bytes }, location.origin, [bytes]);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  // Is de editor er (alleen in het image)?
  useEffect(() => {
    let live = true;
    fetch("/editors/video/", { method: "HEAD", credentials: "same-origin" })
      .then((r) => live && setMissing(!r.ok))
      .catch(() => live && setMissing(true));
    return () => {
      live = false;
    };
  }, []);

  // Waar opgeslagen wordt: naast wat je opende, anders je hoofdmap
  useEffect(() => {
    let live = true;
    (async () => {
      const node = id ? await api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`) : null;
      const folder = node?.parent_id ?? (await api.root()).folder.id;
      if (!live) return;
      const doc: Doc | null = node && PROJECT_FILE.test(node.name) ? { id: node.id, name: node.name, etag: node.etag } : null;
      target.current = new SaveTarget(folder, doc);
      setFile(node);
    })().catch((e) => live && setProblem(errorText(e)));
    return () => {
      live = false;
    };
  }, [id]);

  useEffect(() => {
    async function send(win: Window) {
      if (!file) return;
      if (file.size > MAX_FILE_BYTES) {
        setProblem(t("tools.video.tooBig"));
        return;
      }
      const res = await api.rawRequest(`/api/v1/files/${encodeURIComponent(file.id)}/content`);
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
      if (file.size > MAX_OPEN_BYTES) {
        const blob = await res.blob();
        injectFile(win as Window & typeof globalThis, new File([blob], file.name, { type: file.mime ?? blob.type }));
        return;
      }
      const bytes = await res.arrayBuffer();
      win.postMessage({ type: "filmcraft:open", name: file.name, bytes }, location.origin, [bytes]);
    }
    async function onMessage(ev: MessageEvent) {
      const win = frame.current?.contentWindow;
      if (!win || ev.source !== win || ev.origin !== location.origin) return;
      const msg = parseMessage(ev.data);
      if (!msg) return;
      try {
        if (msg.type === "filmcraft:ready") await send(win);
        else if (msg.type === "filmcraft:dirty") setDirty(msg.dirty);
        else if (msg.type === "filmcraft:failed") setProblem(t("tools.video.failed", { error: msg.error }));
        else if (msg.type === "filmcraft:save") {
          if (!target.current) throw new Error(t("tools.video.saveFailed"));
          const saved = await target.current.save(msg, deps);
          toast(t("tools.video.saved", { name: saved.name }));
        }
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [file]);

  // Niet opgeslagen: eerst vragen voor je de pagina verlaat
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  // Niet geïnstalleerd is een stand, geen fout: een melding zonder alarm (de rooktest van /tools
  // telt alleen echte fouten)
  if (missing) return <p role="status">{t("tools.video.missing")}</p>;
  return (
    <div className="stack tools-editor">
      <EditorHint>
        {file ? t("tools.video.opened", { name: file.name }) : t("tools.video.hint")}
        {dirty && ` · ${t("tools.video.dirty")}`}
      </EditorHint>
      {problem && <p role="alert">{problem}</p>}
      <div className="tools-editor-bar">
        <Button icon="folder" onClick={() => void openFile()}>
          {t("tools.craft.open")}
        </Button>
      </div>
      <iframe
        ref={frame}
        className="tools-video-frame"
        src={EDITOR_URL}
        title={t("tools.items.video-edit.name")}
        onLoad={hostless.attach}
        allow="fullscreen; clipboard-read; clipboard-write"
        allowFullScreen
      />
      <p className="muted small">
        {t("tools.video.about")}{" "}
        <a href="/editors/video/NOTICE" target="_blank" rel="noreferrer">
          {t("tools.video.licenses")}
        </a>
      </p>
      {hostless.dialogs}
    </div>
  );
}
