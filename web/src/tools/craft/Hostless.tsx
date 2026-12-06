// Openen uit en opslaan naar Bestanden voor de editors (hostless.ts; ook naast de bridge, voor
// exports en de eigen Openen-knop van de editor): de vragen
// "van je pc of uit Bestanden?" en "naar Bestanden of naar je pc?".
import { type JSX, type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { FolderPicker } from "../../FolderPicker";
import { errorText, t } from "../../i18n";
import { canWrite, permissionOf } from "../../sharing";
import { Button } from "../../ui/Button";
import { Dialog } from "../../ui/Dialog";
import { toast } from "../../ui/toast";
import { type Doc, MAX_OPEN_BYTES } from "../video/bridge";
import { deps } from "../video/store";
import { CraftTarget } from "./bridge";
import { installHostless, type Picked } from "./hostless";

interface Folder {
  id: string;
  name: string;
}

/** Downloaden in de pagina zelf (niet in het venster van de editor, dat we in de gaten houden). */
export function download(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

async function folderOf(id: string | null): Promise<Folder> {
  if (id) {
    const node = await api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`);
    return { id: node.id, name: node.name };
  }
  const root = (await api.root()).folder;
  return { id: root.id, name: t("browser.picker.mine") };
}

/** Geeft de dialogen en de functie die het iframe na elke load aan de haak slaat. */
export interface Hostless {
  attach: () => void;
  dialogs: JSX.Element;
  /** De knop Openen boven de editor: dezelfde vraag (pc of Bestanden); node als het uit Bestanden kwam */
  choose: () => Promise<{ file: File; node: FileNode | null } | null>;
  /** De knop Opslaan: de volgende download van de editor gaat meteen naar deze plek. Geeft een
   * functie die zegt of er sindsdien iets binnenkwam */
  expectSave: (where: SaveWhere) => () => boolean;
}

export type SaveWhere = "files" | "pc";

/** De gewone bestandskiezer van de pc, vanuit de pagina zelf. */
function fromPc(): Promise<File | null> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.onchange = () => resolve(input.files?.[0] ?? null);
    input.oncancel = () => resolve(null);
    input.click();
  });
}

/** saves=false: alleen openen gaat via ons, downloads blijven van de editor (Tekenen). */
export function useHostless(frame: RefObject<HTMLIFrameElement | null>, on: boolean, saves = true): Hostless {
  const [asking, setAsking] = useState<((r: Picked) => void) | null>(null);
  const [browsing, setBrowsing] = useState(false);
  const [saving, setSaving] = useState<{ name: string; blob: Blob; direct?: boolean } | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [folder, setFolder] = useState<Folder | null>(null);
  // Het laatste bestand uit (of naar) Bestanden: opnieuw opslaan onder die naam in die map overschrijft
  const [doc, setDoc] = useState<{ doc: Doc; folder: string } | null>(null);
  const resolver = useRef<((r: Picked) => void) | null>(null);
  const undo = useRef<(() => void) | null>(null);
  const pickedNode = useRef<FileNode | null>(null);
  const preset = useRef<SaveWhere | null>(null);
  const saved = useRef(0);

  const attach = useCallback(() => {
    undo.current?.();
    undo.current = null;
    const win = frame.current?.contentWindow as (Window & typeof globalThis) | null | undefined;
    if (!on || !win) return;
    try {
      undo.current = installHostless(win, {
        pick: () =>
          new Promise<Picked>((resolve) => {
            resolver.current?.(null);
            resolver.current = resolve;
            setAsking(() => resolve);
          }),
        save: saves
          ? (name, blob) => {
              saved.current++;
              const where = preset.current;
              preset.current = null;
              if (where === "pc") download(name, blob);
              else setSaving({ name, blob, direct: where === "files" });
            }
          : undefined,
      });
    } catch {
      // Niet op onze origin (zou niet mogen): dan werkt de editor gewoon los
    }
  }, [frame, on, saves]);

  useEffect(() => () => undo.current?.(), []);

  const expectSave = useCallback((where: SaveWhere) => {
    preset.current = where;
    const before = saved.current;
    return () => saved.current !== before;
  }, []);

  const choose = useCallback(async () => {
    pickedNode.current = null;
    const r = await new Promise<Picked>((resolve) => {
      resolver.current?.(null);
      resolver.current = resolve;
      setAsking(() => resolve);
    });
    if (r === "pc") {
      const file = await fromPc();
      return file ? { file, node: null } : null;
    }
    if (!r?.length) return null;
    return { file: r[0], node: pickedNode.current };
  }, []);

  // De map voor opslaan: die van het laatste bestand, anders je hoofdmap
  useEffect(() => {
    if (!saving || folder) return;
    let live = true;
    folderOf(null)
      .then((f) => live && setFolder(f))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [saving, folder]);

  // Opslaan via de knop met "In Bestanden": zonder tweede vraag, zodra de map bekend is
  useEffect(() => {
    if (saving?.direct && folder && !busy) void saveToFiles();
  }, [saving, folder]);

  function answer(r: Picked) {
    resolver.current?.(r);
    resolver.current = null;
    setAsking(null);
  }

  async function openFromFiles(node: FileNode) {
    setBrowsing(false);
    if (node.size > MAX_OPEN_BYTES) {
      toast(t("tools.craft.tooBig"), { kind: "error" });
      answer(null);
      return;
    }
    try {
      const res = await api.rawRequest(`/api/v1/files/${encodeURIComponent(node.id)}/content`);
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
      const blob = await res.blob();
      pickedNode.current = node;
      answer([new File([blob], node.name, { type: node.mime ?? blob.type })]);
      if (node.parent_id) {
        setDoc({ doc: { id: node.id, name: node.name, etag: node.etag }, folder: node.parent_id });
        folderOf(node.parent_id)
          .then(setFolder)
          .catch(() => {});
      }
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      answer(null);
    }
  }

  async function saveToFiles() {
    if (!saving || !folder) return;
    setBusy(true);
    try {
      const own = doc && doc.folder === folder.id ? doc.doc : null;
      const target = new CraftTarget(folder.id, own);
      const saved = await target.save({ name: saving.name, saveAs: false, bytes: await saving.blob.arrayBuffer() }, deps);
      setDoc({ doc: saved, folder: folder.id });
      toast(t("tools.video.saved", { name: saved.name }));
      setSaving(null);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      // Dan alsnog de vraag, met een andere map of de pc
      setSaving((s) => (s ? { ...s, direct: false } : s));
    } finally {
      setBusy(false);
    }
  }

  const over = saving && doc && folder && doc.folder === folder.id && doc.doc.name === saving.name;

  const dialogs = (
    <>
      {asking && !browsing && (
        <Dialog
          title={t("tools.craft.openTitle")}
          size="s"
          onClose={() => answer(null)}
          actions={
            <>
              <Button onClick={() => answer(null)}>{t("common.cancel")}</Button>
              <Button onClick={() => answer("pc")}>{t("tools.craft.openPc")}</Button>
              <Button variant="primary" onClick={() => setBrowsing(true)}>
                {t("tools.craft.openFiles")}
              </Button>
            </>
          }
        >
          <p>{t("tools.craft.openWhere")}</p>
        </Dialog>
      )}
      {asking && browsing && (
        <FolderPicker
          title={t("tools.craft.pickFile")}
          action={t("tools.craft.pickFile")}
          startId={doc?.folder ?? null}
          onPick={() => {}}
          onPickFile={(f) => void openFromFiles(f)}
          onClose={() => {
            setBrowsing(false);
            answer(null);
          }}
        />
      )}
      {saving && !saving.direct && !choosing && (
        <Dialog
          title={t("tools.craft.saveTitle", { name: saving.name })}
          size="s"
          onClose={() => setSaving(null)}
          actions={
            <>
              <Button onClick={() => setSaving(null)}>{t("common.cancel")}</Button>
              <Button
                onClick={() => {
                  download(saving.name, saving.blob);
                  setSaving(null);
                }}
              >
                {t("tools.craft.savePc")}
              </Button>
              <Button variant="primary" busy={busy} disabled={!folder} onClick={() => void saveToFiles()}>
                {t("tools.craft.saveFiles")}
              </Button>
            </>
          }
        >
          <p>
            {folder ? t("tools.craft.saveIn", { folder: folder.name }) : "…"}{" "}
            <Button variant="link" onClick={() => setChoosing(true)}>
              {t("tools.craft.otherFolder")}
            </Button>
          </p>
          {over && <p className="muted">{t("tools.craft.saveOver", { name: saving.name })}</p>}
        </Dialog>
      )}
      {saving && choosing && (
        <FolderPicker
          title={t("tools.craft.saveTitle", { name: saving.name })}
          action={t("tools.craft.chooseHere")}
          startId={folder?.id ?? null}
          check={(f) => (canWrite(permissionOf(f)) ? null : t("tools.craft.notYours"))}
          onPick={(id, f) => {
            setFolder({ id, name: f.parent_id ? f.name : t("browser.picker.mine") });
            setChoosing(false);
          }}
          onClose={() => setChoosing(false)}
        />
      )}
    </>
  );
  return { attach, dialogs, choose, expectSave };
}
