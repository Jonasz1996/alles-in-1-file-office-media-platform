// Een PDF openen in Bestanden (bug 13, 6/12): de viewer rendert elke pagina op de server en is
// daardoor traag; Jonas: "het voorbeeld mag weg, open meteen om te bewerken". Een klik (of Enter)
// op een PDF opent daarom meteen een editor die de PDF in de browser zelf tekent: office (als die
// PDF's bewerkt en je mag schrijven), anders de plugin PDF bewerken. Kan geen van beide, dan de
// viewer zoals voorheen. De viewer blijft via rechtsklik → Voorbeeld.

import type { FileNode } from "../api";
import { canEdit } from "../office/actions";
import type { OfficeStatus } from "../office/types";

export type PdfOpen = "office" | "pdf-edit" | null;

const PDF = /\.pdf$/i;

/** Waar een klik op dit bestand heen gaat als het een PDF is; null = de viewer. */
export function pdfOpen(node: FileNode, status: OfficeStatus | null, pluginOn: (id: string) => boolean, guest: boolean): PdfOpen {
  if (guest || node.kind !== "file" || !PDF.test(node.name)) return null;
  const office = canEdit(node, status);
  if (office.visible && office.reason === null) return "office";
  if (pluginOn("pdf-edit")) return "pdf-edit";
  return null;
}
