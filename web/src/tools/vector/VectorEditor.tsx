// Tekenen (Tools): de vector-editor in een iframe (kept.ts). Openen vanuit Bestanden (rechtsklik
// op een svg, pdf, eps, ai of .vectorcraft) geeft ?ids=<id>; de knop Openen en de eigen
// Openen-knop van de editor vragen: van je pc of uit Bestanden (craft/Hostless).
import { type JSX, useEffect, useRef, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { toast } from "../../ui/toast";
import { useHostless } from "../craft/Hostless";
import { injectFile } from "../craft/hostless";
import { MAX_FILE_BYTES, MAX_OPEN_BYTES } from "../video/bridge";
import { deps } from "../video/store";
import { EditorHint } from "../EditorHint";
import { type Kept, KeptWatcher } from "./kept";

const EDITOR = "/editors/vector/";
const POLL_MS = 2000;

interface VectorApi extends Kept {
  captureDownloads(on: boolean): void;
  openFile(name: string, bytes: Uint8Array): Promise<boolean> | boolean;
}

export function VectorEditor(): JSX.Element {
  const { query } = useLocation();
  const id = (query.get("ids") ?? "").split(",")[0] || null;
  const frame = useRef<HTMLIFrameElement>(null);
  const [missing, setMissing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [file, setFile] = useState<FileNode | null>(null);
  const [watcher, setWatcher] = useState<KeptWatcher | null>(null);
  // Alleen openen via ons: wat de editor bewaart, houdt hij zelf bij (captureDownloads, kept.ts)
  const hostless = useHostless(frame, true, false);

  // De knop Openen: uit Bestanden wordt het "het bestand" van de pagina (opslaan ernaast)
  async function openFile() {
    const picked = await hostless.choose();
    if (!picked) return;
    try {
      if (picked.file.size > MAX_FILE_BYTES) throw new Error(t("tools.video.tooBig"));
      const node = picked.node;
      if (node) {
        setFile(node);
        setWatcher(new KeptWatcher(node.parent_id ?? (await api.root()).folder.id, { id: node.id, name: node.name, etag: node.etag }));
        return;
      }
      const vc = (frame.current?.contentWindow as (Window & { vectorcraft?: VectorApi }) | null)?.vectorcraft;
      if (!vc) throw new Error(t("tools.vector.failed"));
      const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
      if (picked.file.size > MAX_OPEN_BYTES && win) {
        injectFile(win, picked.file);
        return;
      }
      await vc.openFile(picked.file.name, new Uint8Array(await picked.file.arrayBuffer()));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  useEffect(() => {
    let live = true;
    fetch(EDITOR, { method: "HEAD", credentials: "same-origin" })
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
      setFile(node);
      setWatcher(new KeptWatcher(folder, node ? { id: node.id, name: node.name, etag: node.etag } : null));
    })().catch((e) => live && setProblem(errorText(e)));
    return () => {
      live = false;
    };
  }, [id]);

  // De editor klaar: opslaan in de pagina houden, het bestand openen, en geregeld kijken
  useEffect(() => {
    if (!watcher) return;
    let live = true;
    let timer: number | undefined;
    const editor = (): VectorApi | undefined =>
      (frame.current?.contentWindow as (Window & { vectorcraft?: VectorApi }) | null)?.vectorcraft;
    async function start() {
      const started = Date.now();
      while (live && !editor()) {
        if (Date.now() - started > 120_000) {
          setProblem(t("tools.vector.failed"));
          return;
        }
        await new Promise((r) => setTimeout(r, 500));
      }
      const vc = editor();
      if (!live || !vc) return;
      vc.captureDownloads(true);
      if (file) {
        if (file.size > MAX_FILE_BYTES) setProblem(t("tools.video.tooBig"));
        else {
          const res = await api.rawRequest(`/api/v1/files/${encodeURIComponent(file.id)}/content`);
          if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
          const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
          // Groot: als bestand (zoals van je pc), niet als bytes in het geheugen
          if (file.size > MAX_OPEN_BYTES && win) {
            const blob = await res.blob();
            injectFile(win, new File([blob], file.name, { type: file.mime ?? blob.type }));
          } else await vc.openFile(file.name, new Uint8Array(await res.arrayBuffer()));
        }
      }
      const tick = async () => {
        const now = editor();
        if (now && watcher && !document.hidden) {
          try {
            for (const saved of await watcher.poll(now, deps)) toast(t("tools.video.saved", { name: saved.name }));
          } catch (e) {
            toast(errorText(e), { kind: "error" });
          }
        }
        if (live) timer = window.setTimeout(tick, POLL_MS);
      };
      timer = window.setTimeout(tick, POLL_MS);
    }
    start().catch((e) => live && setProblem(errorText(e)));
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [watcher, file]);

  // Niet geïnstalleerd is een stand, geen fout: een melding zonder alarm (de rooktest van /tools
  // telt alleen echte fouten)
  if (missing) return <p role="status">{t("tools.video.missing")}</p>;
  return (
    <div className="stack tools-editor">
      <EditorHint>{file ? t("tools.video.opened", { name: file.name }) : t("tools.vector.hint")}</EditorHint>
      {problem && <p role="alert">{problem}</p>}
      <div className="tools-editor-bar">
        <Button icon="folder" onClick={() => void openFile()}>
          {t("tools.craft.open")}
        </Button>
      </div>
      <iframe
        ref={frame}
        className="tools-video-frame"
        src={EDITOR}
        title={t("tools.items.vector-edit.name")}
        onLoad={hostless.attach}
        allow="fullscreen; clipboard-read; clipboard-write"
        allowFullScreen
      />
      <p className="muted small">
        {t("tools.vector.about")}{" "}
        <a href="/editors/vector/NOTICE" target="_blank" rel="noreferrer">
          {t("tools.video.licenses")}
        </a>
      </p>
      {hostless.dialogs}
    </div>
  );
}
