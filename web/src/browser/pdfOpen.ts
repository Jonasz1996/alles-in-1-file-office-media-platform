// Een PDF openen in Bestanden (bug 13, 6/12): de viewer rendert elke pagina op de server en is
// daardoor traag; Jonas: "het voorbeeld mag weg, open meteen om te bewerken". Een klik (of Enter)
// op een PDF opent daarom meteen een editor die de PDF in de browser zelf tekent: office (als die
// PDF's bewerkt en je mag schrijven), anders de plugin PDF bewerken. Kan geen van beide, dan de
// viewer zoals voorheen. De viewer blijft via rechtsklik → Voorbeeld.

import type { FileNode } from "../api";
import { canEdit, openEditor } from "../office/actions";
import { officeStatus } from "../office/api";
import type { OfficeStatus } from "../office/types";
import { pluginOn } from "../plugins";
import { navigate } from "../router";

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

/** Waar een klik nu heen gaat (de stand van office en de plugins van dit moment). */
export const pdfTarget = (node: FileNode, guest: boolean): PdfOpen => pdfOpen(node, officeStatus.get(), pluginOn, guest);

/** Een klik op een bestand: een PDF meteen in een editor openen. false: niet gedaan (de viewer). */
export function openPdf(node: FileNode, guest: boolean): boolean {
  const how = pdfTarget(node, guest);
  if (how === "office") openEditor(node);
  else if (how) navigate(`/tools/pdf-edit?ids=${encodeURIComponent(node.id)}`);
  return how !== null;
}
