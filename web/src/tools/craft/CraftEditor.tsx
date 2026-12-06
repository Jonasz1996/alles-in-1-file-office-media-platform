// Een editor in de browser als plugin: de web-build in een iframe op dezelfde origin
// (/editors/<kind>/). Met de bridge (WordCraft, GridCraft, DeckCraft, PdfCraft) via ?host=parent:
// openen uit Bestanden (?ids=<id>, rechtsklik via tools/editors.ts) en opslaan in Bestanden. Zonder bridge
// (PhotoCraft, DesignCraft, EffectCraft, LightCraft, …): de pagina kijkt mee in hun venster
// (hostless.ts) en vraagt bij openen en opslaan telkens: je pc of Bestanden.
import { EditorHint } from "../EditorHint";
import { type ComponentType, type JSX, useEffect, useRef, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, type MessageKey, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { toast } from "../../ui/toast";
import { MAX_FILE_BYTES, MAX_OPEN_BYTES } from "../video/bridge";
import { deps } from "../video/store";
import { CraftTarget, parseCraft } from "./bridge";
import { download, type SaveWhere, useHostless } from "./Hostless";
import { injectFile, pressSave } from "./hostless";

interface EditorApp {
  /** De plugin-id, ook de tool-id (/tools/<id>) */
  id: string;
  /** /editors/<kind>/ op de server (api/app/routers/editors.py) */
  kind: string;
  /** Het voorvoegsel van de berichten (<prefix>:open …) */
  prefix: string;
  /** Met de bridge ?host=parent: openen uit en opslaan in Bestanden */
  bridge: boolean;
}

/** De editors van deze pagina (Video monteren en Tekenen hebben een eigen pagina). */
export const EDITORS: readonly EditorApp[] = [
  { id: "doc-edit", kind: "word", prefix: "wordcraft", bridge: true },
  { id: "sheet-edit", kind: "sheet", prefix: "gridcraft", bridge: true },
  { id: "slides-edit", kind: "slides", prefix: "deckcraft", bridge: true },
  { id: "pdf-edit", kind: "pdf", prefix: "pdfcraft", bridge: true },
  { id: "photo-edit", kind: "photo", prefix: "photocraft", bridge: false },
  { id: "layout-edit", kind: "layout", prefix: "designcraft", bridge: false },
  { id: "effects-edit", kind: "effects", prefix: "effectcraft", bridge: false },
  { id: "raw-edit", kind: "raw", prefix: "lightcraft", bridge: false },
  { id: "audio-edit", kind: "audio", prefix: "soundcraft", bridge: false },
  { id: "cad-edit", kind: "cad", prefix: "cadcraft", bridge: false },
  { id: "ui-design", kind: "ui", prefix: "figcraft", bridge: false },
  { id: "material-edit", kind: "material", prefix: "materialcraft", bridge: false },
  { id: "texture-paint", kind: "texture", prefix: "texturecraft", bridge: false },
];

function CraftEditor({ app }: { app: EditorApp }): JSX.Element {
  const { query } = useLocation();
  const id = app.bridge ? (query.get("ids") ?? "").split(",")[0] || null : null;
  const base = `/editors/${app.kind}/`;
  const frame = useRef<HTMLIFrameElement>(null);
  const target = useRef<CraftTarget | null>(null);
  const [missing, setMissing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [file, setFile] = useState<FileNode | null>(null);
  const name = t(`tools.items.${app.id}.name` as MessageKey);
  // Ook met de bridge: exports (downloads) en de eigen Openen-knop van de editor gaan zo via Bestanden
  const hostless = useHostless(frame, true);

  // De knop Opslaan: eerst waar (pc of Bestanden), dan Ctrl+S in de editor. Met de bridge komt
  // het als bericht binnen (saveTo), zonder als download (hostless.expectSave)
  const [asking, setAsking] = useState(false);
  const saveTo = useRef<SaveWhere | null>(null);
  function saveIn(where: SaveWhere) {
    setAsking(false);
    const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
    if (!win) return;
    const before = saved.current;
    saveTo.current = where;
    const arrived = hostless.expectSave(where);
    frame.current?.focus();
    pressSave(win);
    window.setTimeout(() => {
      if (saved.current === before && !arrived()) {
        saveTo.current = null;
        toast(t("tools.craft.saveMenu"));
      }
    }, 4000);
  }
  const saved = useRef(0);

  // De knop Openen boven de editor: van je pc of uit Bestanden (zoals bij de PDF-tools)
  async function openFile() {
    const picked = await hostless.choose();
    const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
    if (!picked || !win) return;
    try {
      if (app.bridge) {
        if (picked.file.size > MAX_FILE_BYTES) throw new Error(t("tools.craft.tooBig"));
        const node = picked.node;
        const folder = node?.parent_id ?? (await api.root()).folder.id;
        target.current = new CraftTarget(folder, node ? { id: node.id, name: node.name, etag: node.etag } : null);
        setFile(node);
        // Groot: als bestand (zoals van je pc), niet als bericht
        if (picked.file.size > MAX_OPEN_BYTES) {
          injectFile(win, picked.file);
          return;
        }
        const bytes = await picked.file.arrayBuffer();
        win.postMessage({ type: `${app.prefix}:open`, name: picked.file.name, bytes }, location.origin, [bytes]);
      } else {
        injectFile(win, picked.file);
      }
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  // Staat de plugin aan en is hij geïnstalleerd?
  useEffect(() => {
    let live = true;
    fetch(base, { method: "HEAD", credentials: "same-origin" })
      .then((r) => live && setMissing(!r.ok))
      .catch(() => live && setMissing(true));
    return () => {
      live = false;
    };
  }, [base]);

  // Waar opgeslagen wordt: naast wat je opende, anders je hoofdmap
  useEffect(() => {
    if (!app.bridge) return;
    let live = true;
    (async () => {
      const node = id ? await api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`) : null;
      const folder = node?.parent_id ?? (await api.root()).folder.id;
      if (!live) return;
      target.current = new CraftTarget(folder, node ? { id: node.id, name: node.name, etag: node.etag } : null);
      setFile(node);
    })().catch((e) => live && setProblem(errorText(e)));
    return () => {
      live = false;
    };
  }, [id, app.bridge]);

  useEffect(() => {
    if (!app.bridge) return;
    async function send(win: Window) {
      if (!file) return;
      if (file.size > MAX_FILE_BYTES) {
        setProblem(t("tools.craft.tooBig"));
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
      win.postMessage({ type: `${app.prefix}:open`, name: file.name, bytes }, location.origin, [bytes]);
    }
    async function onMessage(ev: MessageEvent) {
      const win = frame.current?.contentWindow;
      if (!win || ev.source !== win || ev.origin !== location.origin) return;
      const msg = parseCraft(app.prefix, ev.data);
      if (!msg) return;
      try {
        if (msg.kind === "ready") await send(win);
        else if (msg.kind === "dirty") setDirty(msg.dirty);
        else if (msg.kind === "failed") setProblem(t("tools.craft.failed", { error: msg.error }));
        else {
          saved.current++;
          const where = saveTo.current;
          saveTo.current = null;
          if (where === "pc") {
            download(msg.name, new Blob([msg.bytes]));
            return;
          }
          if (!target.current) throw new Error(t("tools.video.saveFailed"));
          const made = await target.current.save(msg, deps);
          toast(t("tools.video.saved", { name: made.name }));
        }
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [file, app]);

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
        {!app.bridge
          ? t("tools.craft.standalone")
          : file
            ? t("tools.craft.opened", { name: file.name })
            : t("tools.craft.hint", { name })}
        {dirty && ` · ${t("tools.video.dirty")}`}
      </EditorHint>
      {problem && <p role="alert">{problem}</p>}
      <div className="tools-editor-bar">
        <Button icon="folder" onClick={() => void openFile()}>
          {t("tools.craft.open")}
        </Button>
        <Button icon="download" onClick={() => setAsking(true)}>
          {t("tools.craft.save")}
        </Button>
        <span className="muted small">{t("tools.craft.saveWhere")}</span>
      </div>
      <iframe
        ref={frame}
        className="tools-video-frame"
        src={app.bridge ? `${base}?host=parent` : base}
        title={name}
        onLoad={hostless.attach}
        allow="fullscreen; clipboard-read; clipboard-write"
        allowFullScreen
      />
      <p className="muted small">
        {t("tools.craft.about")}{" "}
        <a href={`${base}NOTICE`} target="_blank" rel="noreferrer">
          {t("tools.video.licenses")}
        </a>
      </p>
      {hostless.dialogs}
      {asking && (
        <Dialog
          title={t("tools.craft.saveAsk")}
          size="s"
          onClose={() => setAsking(false)}
          actions={
            <>
              <Button onClick={() => setAsking(false)}>{t("common.cancel")}</Button>
              <Button onClick={() => saveIn("pc")}>{t("tools.craft.savePc")}</Button>
              <Button variant="primary" data-autofocus onClick={() => saveIn("files")}>
                {t("tools.craft.saveFiles")}
              </Button>
            </>
          }
        >
          <p>{t("tools.craft.saveWhereAsk")}</p>
        </Dialog>
      )}
    </div>
  );
}

const made = new Map<string, ComponentType>();

/** De pagina voor één editor (de tools-registry laadt die per id). */
export function editorPage(id: string): ComponentType {
  let page = made.get(id);
  if (!page) {
    const app = EDITORS.find((e) => e.id === id);
    if (!app) throw new Error(`geen editor ${id}`);
    page = () => <CraftEditor app={app} />;
    made.set(id, page);
  }
  return page;
}
