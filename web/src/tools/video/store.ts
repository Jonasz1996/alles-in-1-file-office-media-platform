// Opslaan uit een editor in de browser naar Bestanden (video monteren en tekenen): overschrijven
// met If-Match (een nieuwe versie), of een nieuw bestand in een map (bij een bezette naam een
// andere naam).
import { api, type FileNode } from "../../api";
import { t } from "../../i18n";
import { uploadFile } from "../../upload";
import { putContent } from "../../viewer/textEdit";
import type { SaveDeps } from "./bridge";

export const deps: SaveDeps = {
  async overwrite(doc, body) {
    return (await putContent(api, doc.id, body, doc.etag)).etag;
  },
  async create(folder, name, body) {
    const id = await uploadFile(api, folder, new File([body], name), () => {}, { meta: { conflict: "rename" } });
    if (!id) throw new Error(t("tools.video.saveFailed"));
    const node = await api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`);
    return { id: node.id, name: node.name, etag: node.etag };
  },
};
