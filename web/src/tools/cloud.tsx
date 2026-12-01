// Openen uit en opslaan naar Bestanden voor alle tools (zoals de Craft-editors, craft/Hostless.tsx):
//
// - FromFiles: een knop naast "kiezen" in FilePicker (parts.tsx) die een bestand uit Bestanden
//   haalt en het doorgeeft alsof het van de pc kwam.
// - askSave: wat een tool vroeger meteen downloadde (downloadBlob), vraagt nu eerst "Opslaan in
//   Bestanden" (een map naar keuze) of "Downloaden naar mijn pc". SaveHost (in OneTool) toont die
//   vraag. Nog eens opslaan onder dezelfde naam in dezelfde map = een nieuwe versie, geen kopie.
import { type JSX, useEffect, useState } from "react";
import { api, errorFromBody, type FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, t } from "../i18n";
import { canWrite, permissionOf } from "../sharing";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { toast } from "../ui/toast";
import { type Doc, MAX_OPEN_BYTES, type SaveDeps } from "./video/bridge";
import { deps } from "./video/store";

interface Folder {
  id: string;
  name: string;
}

interface Ask {
  name: string;
  blob: Blob;
}

/** Een bestand meteen naar de pc (de oude downloadBlob). */
export function downloadToPc(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// De vragen die nog open staan (een tool kan er meerdere na elkaar geven) en wie meekijkt
let queue: Ask[] = [];
const listeners = new Set<() => void>();
let hosts = 0;
// De map van de laatste keer (in dit tabblad): daar begint de volgende vraag
let lastFolder: Folder | null = null;
// Wat we in deze sessie al opsloegen, per "map/naam": nog eens = een nieuwe versie
const saved = new Map<string, Doc>();

function changed(): void {
  for (const f of listeners) f();
}

/** Vraag waar een bestand heen moet. Zonder SaveHost op de pagina: meteen downloaden. */
export function askSave(blob: Blob, name: string): void {
  if (hosts === 0) {
    downloadToPc(blob, name);
    return;
  }
  queue = [...queue, { name, blob }];
  changed();
}

/** Opslaan in een map van Bestanden: dezelfde naam in dezelfde map als eerder = nieuwe versie. */
export async function saveIn(folder: string, name: string, blob: Blob, d: SaveDeps = deps): Promise<Doc> {
  const key = `${folder}/${name}`;
  const known = saved.get(key);
  let doc: Doc;
  if (known) {
    doc = { ...known, etag: await d.overwrite(known, blob) };
  } else {
    doc = await d.create(folder, name, blob);
  }
  saved.set(key, doc);
  // Kreeg het een andere naam (bezet), dan is ook die naam voortaan van ons
  if (doc.name !== name) saved.set(`${folder}/${doc.name}`, doc);
  return doc;
}

/** Alleen voor tests. */
export function resetCloud(): void {
  queue = [];
  saved.clear();
  lastFolder = null;
  hosts = 0;
}

async function rootFolder(): Promise<Folder> {
  const root = (await api.root()).folder;
  return { id: root.id, name: t("browser.picker.mine") };
}

/** De vraag "naar Bestanden of naar je pc?" voor wat de tools aanbieden. Eén keer per pagina. */
export function SaveHost(): JSX.Element | null {
  const [, tick] = useState(0);
  const [folder, setFolder] = useState<Folder | null>(lastFolder);
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    hosts++;
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    return () => {
      hosts--;
      listeners.delete(f);
      queue = [];
    };
  }, []);

  const ask = queue[0] ?? null;

  useEffect(() => {
    if (!ask || folder) return;
    let live = true;
    rootFolder()
      .then((f) => live && setFolder(f))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [ask, folder]);

  if (!ask) return null;

  function done() {
    queue = queue.slice(1);
    changed();
  }

  async function toFiles() {
    if (!ask || !folder) return;
    setBusy(true);
    try {
      const doc = await saveIn(folder.id, ask.name, ask.blob);
      lastFolder = folder;
      toast(t("tools.video.saved", { name: doc.name }));
      done();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (choosing) {
    return (
      <FolderPicker
        title={t("tools.craft.saveTitle", { name: ask.name })}
        action={t("tools.craft.chooseHere")}
        startId={folder?.id ?? null}
        check={(f) => (canWrite(permissionOf(f)) ? null : t("tools.craft.notYours"))}
        onPick={(id, f) => {
          setFolder({ id, name: f.parent_id ? f.name : t("browser.picker.mine") });
          setChoosing(false);
        }}
        onClose={() => setChoosing(false)}
      />
    );
  }

  const over = folder && saved.has(`${folder.id}/${ask.name}`);
  return (
    <Dialog
      title={t("tools.craft.saveTitle", { name: ask.name })}
      size="s"
      onClose={done}
      actions={
        <>
          <Button onClick={done}>{t("common.cancel")}</Button>
          <Button
            onClick={() => {
              downloadToPc(ask.blob, ask.name);
              done();
            }}
          >
            {t("tools.craft.savePc")}
          </Button>
          <Button variant="primary" busy={busy} disabled={!folder} onClick={() => void toFiles()}>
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
      {over && <p className="muted">{t("tools.craft.saveOver", { name: ask.name })}</p>}
    </Dialog>
  );
}

/** Een bestand uit Bestanden halen als File (zoals van de pc). */
export async function fetchFile(node: FileNode): Promise<File> {
  if (node.size > MAX_OPEN_BYTES) throw new Error(t("tools.craft.tooBig"));
  const res = await api.rawRequest(`/api/v1/files/${encodeURIComponent(node.id)}/content`);
  if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
  const blob = await res.blob();
  return new File([blob], node.name, { type: node.mime ?? blob.type });
}

/** De knop "Uit Bestanden": kies een bestand in Bestanden; onFile krijgt het als File. */
export function FromFiles({ onFile }: { onFile(f: File): void }): JSX.Element {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  async function pick(node: FileNode) {
    setOpen(false);
    setBusy(true);
    try {
      onFile(await fetchFile(node));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button icon="folder" busy={busy} onClick={() => setOpen(true)}>
        {t("tools.craft.openFiles")}
      </Button>
      {open && (
        <FolderPicker
          title={t("tools.craft.pickFile")}
          action={t("tools.craft.pickFile")}
          startId={lastFolder?.id ?? null}
          onPick={() => {}}
          onPickFile={(f) => void pick(f)}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
