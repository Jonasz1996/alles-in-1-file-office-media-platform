// Welke editor-plugin een bestand uit Bestanden opent (rechtsklik "Bewerken in …"), in volgorde.
// Klein gehouden: dit zit in de route Bestanden. De pagina's zelf: tools/craft (de bridge
// ?host=parent), tools/video en tools/vector. De plugins: api/app/plugins/catalog.py.
const EDIT: readonly [string, RegExp][] = [
  ["video-edit", /\.(mp4|m4v|mov|webm|mkv|fcproj)$/i],
  ["vector-edit", /\.(svgz?|eps|ai|vectorcraft)$/i],
  ["doc-edit", /\.(docx?|dotx|odt|rtf)$/i],
  ["sheet-edit", /\.(xlsx|xlsm|xls|ods|csv)$/i],
  ["slides-edit", /\.(pptx|potx|ppsx|ppt)$/i],
  ["pdf-edit", /\.pdf$/i],
  ["diagram-edit", /\.(diagram|drawio)$/i],
];

/** De eerste editor die dit bestand opent en waarvan de plugin aan staat (zijn id). */
export function editorFor(name: string, on: (id: string) => boolean): string | undefined {
  return EDIT.find(([id, re]) => re.test(name) && on(id))?.[0];
}
