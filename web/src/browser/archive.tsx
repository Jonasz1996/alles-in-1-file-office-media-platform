// Archieven, pas geladen bij het kiezen (zodat de route Bestanden klein blijft):
// - "Inpakken als…" (actions.ts): de naam vragen, waarvan de extensie het formaat kiest (zip, 7z,
//   tar, tar.gz);
// - "Uitpakken naar…" (useBrowserUi.tsx): de mappenkiezer, dan uitpakken in die map. Staat er in
//   het archief bovenaan maar één map of bestand, dan zet de server dat er rechtstreeks in.

import type { JSX } from "react";
import { api, type FileNode } from "../api";
import { FolderPicker } from "../FolderPicker";
import { errorText, t } from "../i18n";
import { canWrite, permissionOf } from "../sharing";
import { prompt } from "../ui/dialogs";
import { toast } from "../ui/toast";

/** Een archief als naam (zoals ARCHIVE_FILE in actions.ts, dat dit bestand niet importeert) */
const ARCHIVE_NAME = /\.(zip|7z|rar|tar|tgz|tbz2?|txz|tzst|tar\.(gz|bz2|xz|zst))$/i;

/** Waarin de server kan inpakken: de extensie van de naam kiest het formaat */
const PACK_FORMAT = /\.(zip|7z|tar\.gz|tar)$/i;

/** De naam voor "Inpakken als…": het eerste item (of "archief") met .zip erachter. */
export function packName(sel: readonly FileNode[]): string {
  const base = sel.length === 1 ? sel[0].name.replace(ARCHIVE_NAME, "") || sel[0].name : t("browser.actions.packDefault");
  return `${base}.zip`;
}

/** Het formaat uit de getypte naam ("foto's.7z" → 7z), of null als de server het niet kent. */
export function packFormat(name: string): "zip" | "7z" | "tar" | "tar.gz" | null {
  const m = PACK_FORMAT.exec(name.trim());
  return m ? (m[1].toLowerCase() as "zip" | "7z" | "tar" | "tar.gz") : null;
}

/** "Inpakken als…": de naam vragen (de extensie kiest zip, 7z, tar of tar.gz), dan inpakken. */
export async function packAs(sel: readonly FileNode[]): Promise<void> {
  const name = await prompt({
    title: t("browser.actions.packAsTitle", { n: sel.length, name: sel[0]?.name ?? "" }),
    label: t("browser.actions.packAsLabel"),
    initial: packName(sel),
    confirm: t("browser.actions.packAsConfirm"),
    selectBaseName: true,
    validate: (v) => (v.trim() && packFormat(v) ? null : t("browser.actions.packAsFormat")),
  });
  const format = name ? packFormat(name) : null;
  if (!name || !format) return;
  try {
    const made = await api.request<FileNode>("POST", "/api/v1/tools/archive/pack", { ids: sel.map((n) => n.id), name: name.trim(), format });
    toast(t("browser.actions.packed", { name: made.name }));
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

/** De mappenkiezer voor "Uitpakken naar…"; onDone krijgt wat bovenaan kwam en de gekozen map. */
export function ExtractPicker({
  node,
  startId,
  onClose,
  onDone,
  onError,
}: {
  node: FileNode;
  startId: string | null;
  onClose: () => void;
  onDone: (made: FileNode, folder: FileNode) => void;
  onError: (message: string) => void;
}): JSX.Element {
  return (
    <FolderPicker
      title={t("browser.picker.extractTitle", { name: node.name })}
      action={t("browser.picker.extractHere")}
      startId={startId}
      check={(folder) => (canWrite(permissionOf(folder)) ? null : t("browser.reasons.readOnly"))}
      onPick={(_id, folder) => {
        onClose();
        void (async () => {
          try {
            const made = await api.request<FileNode>("POST", "/api/v1/tools/archive/extract", { id: node.id, folder_id: folder.id });
            onDone(made, folder);
            toast(t("browser.actions.extractedTo", { folder: folder.name, name: made.name }));
          } catch (e) {
            onError(errorText(e));
          }
        })();
      }}
      onClose={onClose}
    />
  );
}
