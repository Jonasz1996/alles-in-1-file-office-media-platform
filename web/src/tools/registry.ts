// De lijst van tools op /tools. Elke tool laadt pas als je hem opent (een eigen chunk per groep),
// zodat de overzichtspagina klein blijft. Een nieuwe tool: een regel hier, een component en
// tools.items.<id> in de woordenboeken.

import type { ComponentType } from "react";
import type { IconName } from "../ui/Icon";
import { loadAreas } from "../i18n";

export type ToolCategory = "convert" | "pdf" | "text" | "data" | "security" | "numbers" | "network";
export const CATEGORIES: readonly ToolCategory[] = ["convert", "pdf", "text", "data", "security", "numbers", "network"];

export interface ToolDef {
  id: string;
  cat: ToolCategory;
  icon: IconName;
  /** Extra zoekwoorden (naast de naam en de omschrijving) */
  keywords: string;
  load(): Promise<ComponentType>;
  /** Niet voor een gast (heeft eigen bestanden nodig) */
  own?: boolean;
  /** Hoort bij deze plugin (docs/plugins.md): alleen zichtbaar als die aan staat */
  plugin?: string;
}

/** De tabbladen bovenaan /tools (Jonas 7-12): Converteren (ConvertX-achtig), IT-tools (IT-Tools-
 * achtig) en PDF-tools (Stirling-achtig). Elk tabblad heeft een eigen adres: /tools/<tab>. */
export type ToolTab = "converteren" | "it-tools" | "pdf-tools";
export const TABS: readonly ToolTab[] = ["converteren", "it-tools", "pdf-tools"];

export function isTab(x: string | undefined): x is ToolTab {
  return !!x && (TABS as readonly string[]).includes(x);
}

/** In welk tabblad een tool staat: omzetten en tekst uit afbeeldingen bij Converteren, PDF bij
 * PDF-tools, de rest (tekst, data, beveiliging, getallen, netwerk) bij IT-tools. */
export function tabOf(d: ToolDef): ToolTab {
  if (d.cat === "pdf") return "pdf-tools";
  if (d.cat === "convert" || d.id === "ocr-image") return "converteren";
  return "it-tools";
}

/** Een editor (Studio): een tool van een eigen plugin. De tools van de plugin `tools` (de tools
 * op de server: PDF, omzetten, ...) zijn gewone tools en staan op /tools. */
export function isEditor(d: ToolDef): boolean {
  return !!d.plugin && d.plugin !== "tools";
}

/** De tools die je ziet: zonder plugin, of met een plugin die aan staat. */
export function visibleTools(on: ReadonlySet<string> | null): readonly ToolDef[] {
  return TOOLS.filter((d) => !d.plugin || (on?.has(d.plugin) ?? false));
}

const text = () => import("./dev/TextTools");
const data = () => import("./dev/DataTools");
const sec = () => import("./dev/SecurityTools");
const num = () => import("./dev/NumberTools");
const pdf = () => import("./pdf/PdfTool");
const tr = () => import("./translate/Translate");
const conv = () => import("./convert/ImageConvert");
const docs = () => import("./convert/DocConvert");
const more = () => import("./dev/MoreTools");
const more3 = () => import("./dev/MoreTools3");
const more4 = () => import("./dev/MoreTools4");
const more5 = () => import("./dev/MoreTools5");
// De editors-plugins met de bridge of los (tools/craft, tools/editors.ts)
const craft = (id: string) => () => import("./craft/CraftEditor").then((m) => m.editorPage(id));

export const TOOLS: readonly ToolDef[] = [
  // Omzetten (fase 10): afbeeldingen; audio en video volgen
  { id: "image", cat: "convert", icon: "image", keywords: "afbeelding foto omzetten heic jpg png webp avif verkleinen exif gps metadata draaien bijsnijden crop", plugin: "tools", load: () => conv().then((m) => m.ImageConvert) },
  { id: "media", cat: "convert", icon: "video", keywords: "audio video omzetten converteren mp4 mkv webm mov avi gif mp3 m4a aac ogg opus flac wav resolutie knippen inkorten geluid eruit dempen convertx ffmpeg", plugin: "tools", load: () => import("./convert/MediaConvert").then((m) => m.MediaConvert) },
  { id: "document", cat: "convert", icon: "document", keywords: "document word docx odt rtf txt pdf excel xlsx ods csv powerpoint pptx odp omzetten", load: () => docs().then((m) => m.DocConvert) },
  { id: "image-info", cat: "convert", icon: "info", keywords: "foto informatie exif gps locatie camera metadata afbeelding", plugin: "tools", load: () => import("./convert/ImageInfo").then((m) => m.ImageInfo) },
  { id: "favicon", cat: "convert", icon: "image", keywords: "favicon icoon ico apple-touch-icon manifest website pwa", plugin: "tools", load: () => import("./convert/Favicon").then((m) => m.Favicon) },
  { id: "animation", cat: "convert", icon: "image", keywords: "animatie gif webp bewegend geanimeerd diavoorstelling frames afbeeldingen na elkaar", plugin: "tools", load: () => import("./convert/Animation").then((m) => m.Animation) },
  // Video monteren in de browser (plugin video-edit: FilmCraft als download, tools/video/bridge.ts)
  { id: "video-edit", cat: "convert", icon: "video", keywords: "video monteren knippen bewerken editor film tijdlijn montage clip ondertitels exporteren mp4 fcproj", own: true, plugin: "video-edit", load: () => import("./video/VideoEditor").then((m) => m.VideoEditor) },
  // Tekenen in de browser (plugin vector-edit: VectorCraft als download, tools/vector/kept.ts)
  { id: "vector-edit", cat: "convert", icon: "image", keywords: "tekenen vector illustratie logo svg pdf eps ai pen bezier vormen editor illustrator", own: true, plugin: "vector-edit", load: () => import("./vector/VectorEditor").then((m) => m.VectorEditor) },
  // De andere editors als plugin (tools/editors.ts): met de bridge (openen en opslaan in Bestanden)
  { id: "doc-edit", cat: "convert", icon: "document", keywords: "tekstverwerker word docx odt rtf brief document schrijven bewerken editor", own: true, plugin: "doc-edit", load: craft("doc-edit") },
  { id: "sheet-edit", cat: "convert", icon: "grid", keywords: "rekenblad spreadsheet excel xlsx ods csv tabel formules bewerken editor", own: true, plugin: "sheet-edit", load: craft("sheet-edit") },
  { id: "slides-edit", cat: "convert", icon: "document", keywords: "presentatie dia's slides powerpoint pptx bewerken editor", own: true, plugin: "slides-edit", load: craft("slides-edit") },
  // Diagrammen tekenen (plugin diagrammen, docs/diagrammen.md): zelf gebouwd, geen download
  { id: "diagram-edit", cat: "convert", icon: "grid", keywords: "diagram stroomschema flowchart organigram netwerk visio draw.io drawio schema uml tekenen", own: true, plugin: "diagrammen", load: () => Promise.all([import("../diagram/DiagramEditor"), loadAreas(["diagram"])]).then(([m]) => m.DiagramEditor) },
  { id: "pdf-edit", cat: "pdf", icon: "pdf", keywords: "pdf bewerken lezen annoteren ordenen ondertekenen formulier editor", own: true, plugin: "pdf-edit", load: craft("pdf-edit") },
  // ... en los in de browser (openen met de bestandskiezer, opslaan = downloaden)
  { id: "photo-edit", cat: "convert", icon: "image", keywords: "foto bewerken photoshop lagen maskers psd retoucheren editor", own: true, plugin: "photo-edit", load: craft("photo-edit") },
  { id: "layout-edit", cat: "convert", icon: "document", keywords: "opmaak dtp indesign pagina folder brochure tijdschrift editor", own: true, plugin: "layout-edit", load: craft("layout-edit") },
  { id: "effects-edit", cat: "convert", icon: "video", keywords: "effecten motion graphics after effects animatie compositie vfx editor", own: true, plugin: "effects-edit", load: craft("effects-edit") },
  { id: "raw-edit", cat: "convert", icon: "image", keywords: "raw ontwikkelen lightroom fotobibliotheek belichting kleur editor", own: true, plugin: "raw-edit", load: craft("raw-edit") },
  { id: "audio-edit", cat: "convert", icon: "video", keywords: "audio geluid monteren mixen opnemen podcast muziek sporen wav mp3 daw pro tools editor", own: true, plugin: "audio-edit", load: craft("audio-edit") },
  { id: "cad-edit", cat: "convert", icon: "grid", keywords: "cad technisch tekenen plattegrond dxf dwg autocad maten lagen editor", own: true, plugin: "cad-edit", load: craft("cad-edit") },
  { id: "ui-design", cat: "convert", icon: "image", keywords: "ui ux ontwerp design prototype mockup wireframe scherm app website figma editor", own: true, plugin: "ui-design", load: craft("ui-design") },
  { id: "material-edit", cat: "convert", icon: "image", keywords: "materiaal pbr textuur nodes 3d substance designer normal roughness editor", own: true, plugin: "material-edit", load: craft("material-edit") },
  { id: "texture-paint", cat: "convert", icon: "image", keywords: "textuur schilderen 3d model gltf obj substance painter penseel editor", own: true, plugin: "texture-paint", load: craft("texture-paint") },
  { id: "collage", cat: "convert", icon: "image", keywords: "collage samenvoegen naast elkaar onder elkaar raster foto afbeeldingen plakken", plugin: "tools", load: () => import("./convert/Collage").then((m) => m.Collage) },
  // PDF (Stirling-achtig): het werk doet de server (app/routers/pdf_tools.py)
  { id: "pdf-merge", cat: "pdf", icon: "pdf", keywords: "pdf samenvoegen merge combineren", plugin: "tools", load: () => pdf().then((m) => m.PdfMerge) },
  { id: "pdf-insert", cat: "pdf", icon: "pdf", keywords: "pdf pagina invoegen toevoegen insert tussenvoegen", plugin: "tools", load: () => pdf().then((m) => m.PdfInsert) },
  { id: "pdf-split", cat: "pdf", icon: "pdf", keywords: "pdf splitsen split", plugin: "tools", load: () => pdf().then((m) => m.PdfSplit) },
  { id: "pdf-pages", cat: "pdf", icon: "pdf", keywords: "pdf paginas kiezen herschikken volgorde extract", plugin: "tools", load: () => pdf().then((m) => m.PdfPages) },
  { id: "pdf-remove", cat: "pdf", icon: "pdf", keywords: "pdf paginas verwijderen weghalen delete", plugin: "tools", load: () => pdf().then((m) => m.PdfRemove) },
  { id: "pdf-rotate", cat: "pdf", icon: "rotate", keywords: "pdf draaien roteren rotate", plugin: "tools", load: () => pdf().then((m) => m.PdfRotate) },
  { id: "pdf-compress", cat: "pdf", icon: "zoom-out", keywords: "pdf comprimeren kleiner compress verkleinen", plugin: "tools", load: () => pdf().then((m) => m.PdfCompress) },
  { id: "pdf-images", cat: "pdf", icon: "image", keywords: "afbeeldingen foto jpg png naar pdf scan", plugin: "tools", load: () => pdf().then((m) => m.PdfImages) },
  { id: "pdf-to_images", cat: "pdf", icon: "image", keywords: "pdf naar afbeeldingen jpg png", plugin: "tools", load: () => pdf().then((m) => m.PdfToImages) },
  { id: "pdf-numbers", cat: "pdf", icon: "list", keywords: "pdf paginanummers nummeren", plugin: "tools", load: () => pdf().then((m) => m.PdfNumbers) },
  { id: "pdf-watermark", cat: "pdf", icon: "tag", keywords: "pdf watermerk stempel concept", plugin: "tools", load: () => pdf().then((m) => m.PdfWatermark) },
  { id: "pdf-unlock", cat: "pdf", icon: "settings", keywords: "pdf wachtwoord ontgrendelen unlock beveiliging", plugin: "tools", load: () => pdf().then((m) => m.PdfUnlock) },
  { id: "pdf-text", cat: "pdf", icon: "document", keywords: "pdf tekst eruit halen extract txt", plugin: "tools", load: () => pdf().then((m) => m.PdfText) },
  { id: "pdf-ocr", cat: "pdf", icon: "search", keywords: "pdf ocr tekstherkenning scan doorzoekbaar zoeken kopieren", plugin: "tools", load: () => pdf().then((m) => m.PdfOcr) },
  { id: "pdf-crop", cat: "pdf", icon: "pdf", keywords: "pdf bijsnijden crop marges snijden", plugin: "tools", load: () => pdf().then((m) => m.PdfCrop) },
  { id: "pdf-nup", cat: "pdf", icon: "grid", keywords: "pdf 2 4 per vel blad n-up afdrukken boekje", plugin: "tools", load: () => pdf().then((m) => m.PdfNup) },
  { id: "pdf-scale", cat: "pdf", icon: "pdf", keywords: "pdf schalen formaat a4 letter verkleinen vergroten", plugin: "tools", load: () => pdf().then((m) => m.PdfScale) },
  { id: "pdf-blank", cat: "pdf", icon: "pdf", keywords: "pdf lege paginas verwijderen blanco scan achterkant", plugin: "tools", load: () => pdf().then((m) => m.PdfBlank) },
  { id: "pdf-add_blank", cat: "pdf", icon: "pdf", keywords: "pdf lege pagina invoegen toevoegen blanco notities dubbelzijdig printen", plugin: "tools", load: () => pdf().then((m) => m.PdfAddBlank) },
  { id: "pdf-extract_images", cat: "pdf", icon: "image", keywords: "pdf afbeeldingen eruit halen extract fotos", plugin: "tools", load: () => pdf().then((m) => m.PdfExtractImages) },
  { id: "pdf-add_image", cat: "pdf", icon: "image", keywords: "pdf logo handtekening afbeelding toevoegen stempel", plugin: "tools", load: () => pdf().then((m) => m.PdfAddImage) },
  { id: "pdf-sign", cat: "pdf", icon: "rename", keywords: "pdf handtekening ondertekenen tekenen signature sign", plugin: "tools", load: () => pdf().then((m) => m.PdfSign) },
  { id: "pdf-flatten", cat: "pdf", icon: "pdf", keywords: "pdf plat maken flatten formulier vastzetten opmerkingen", plugin: "tools", load: () => pdf().then((m) => m.PdfFlatten) },
  { id: "pdf-redact", cat: "pdf", icon: "pdf", keywords: "pdf weglakken redact zwart anonimiseren privacy iban rijksregisternummer", plugin: "tools", load: () => pdf().then((m) => m.PdfRedact) },
  { id: "pdf-strip_meta", cat: "pdf", icon: "pdf", keywords: "pdf metadata wissen auteur titel privacy eigenschappen", plugin: "tools", load: () => pdf().then((m) => m.PdfStripMeta) },
  { id: "pdf-protect", cat: "pdf", icon: "settings", keywords: "pdf wachtwoord erop beveiligen versleutelen encrypt protect rechten afdrukken kopieren permissions", plugin: "tools", load: () => pdf().then((m) => m.PdfProtect) },
  { id: "pdf-metadata", cat: "pdf", icon: "rename", keywords: "pdf metadata wijzigen titel auteur onderwerp trefwoorden eigenschappen change metadata", plugin: "tools", load: () => pdf().then((m) => m.PdfMetadata) },
  { id: "pdf-repair", cat: "pdf", icon: "check", keywords: "pdf herstellen repareren kapot beschadigd repair", plugin: "tools", load: () => pdf().then((m) => m.PdfRepair) },
  { id: "pdf-sanitize", cat: "pdf", icon: "warning", keywords: "pdf opschonen javascript bijlagen links verwijderen sanitize veilig", plugin: "tools", load: () => pdf().then((m) => m.PdfSanitize) },
  { id: "pdf-remove_annots", cat: "pdf", icon: "pdf", keywords: "pdf opmerkingen annotaties verwijderen markeringen notities remove annotations", plugin: "tools", load: () => pdf().then((m) => m.PdfRemoveAnnots) },
  { id: "pdf-overlay", cat: "pdf", icon: "pdf", keywords: "pdf overlay briefpapier achtergrond sjabloon over elkaar leggen underlay", plugin: "tools", load: () => pdf().then((m) => m.PdfOverlay) },
  { id: "pdf-single_page", cat: "pdf", icon: "pdf", keywords: "pdf een lange pagina onder elkaar single large page samenvoegen pagina's", plugin: "tools", load: () => pdf().then((m) => m.PdfSinglePage) },
  { id: "pdf-export", cat: "pdf", icon: "pdf", keywords: "pdf naar word docx excel xlsx csv html markdown omzetten bewerkbaar tabel", plugin: "tools", load: () => pdf().then((m) => m.PdfExport) },
  { id: "pdf-recolor", cat: "pdf", icon: "pdf", keywords: "pdf kleuren omkeren negatief donker grijs zwart-wit sepia contrast vervangen", plugin: "tools", load: () => pdf().then((m) => m.PdfRecolor) },
  { id: "pdf-scan", cat: "pdf", icon: "pdf", keywords: "pdf scan effect nep gescand fake scan scanner", plugin: "tools", load: () => pdf().then((m) => m.PdfScan) },
  { id: "pdf-remove_images", cat: "pdf", icon: "pdf", keywords: "pdf afbeeldingen verwijderen weg foto's alleen tekst inkt besparen", plugin: "tools", load: () => pdf().then((m) => m.PdfRemoveImages) },
  { id: "pdf-javascript", cat: "pdf", icon: "pdf", keywords: "pdf javascript tonen scripts veilig controleren show js", plugin: "tools", load: () => pdf().then((m) => m.PdfJavascript) },
  { id: "pdf-bookmarks", cat: "pdf", icon: "pdf", keywords: "pdf bladwijzers inhoudsopgave toc outline bookmarks bewerken hoofdstukken", plugin: "tools", load: () => pdf().then((m) => m.PdfBookmarks) },
  { id: "pdf-attach", cat: "pdf", icon: "pdf", keywords: "pdf bijlage toevoegen insluiten attachment embed bestand", plugin: "tools", load: () => pdf().then((m) => m.PdfAttach) },
  { id: "pdf-attachments", cat: "pdf", icon: "pdf", keywords: "pdf bijlagen eruit halen uitpakken attachments extract", plugin: "tools", load: () => pdf().then((m) => m.PdfAttachments) },
  { id: "pdf-inspect", cat: "pdf", icon: "info", keywords: "pdf info eigenschappen metadata lettertypen versie beveiliging", plugin: "tools", load: () => pdf().then((m) => m.PdfInspect) },
  { id: "pdf-compare", cat: "pdf", icon: "pdf", keywords: "pdf vergelijken compare verschil diff twee versies", plugin: "tools", load: () => import("./pdf/PdfCompare").then((m) => m.PdfCompare) },
  // Vertalen (LibreTranslate-achtig): via de motor die een beheerder instelt
  { id: "translate", cat: "text", icon: "language", keywords: "vertalen translate taal ondertitels srt libretranslate", plugin: "tools", load: () => tr().then((m) => m.Translate) },
  { id: "ocr-image", cat: "text", icon: "image", keywords: "ocr tekst uit afbeelding foto scan schermafdruk herkennen image to text", plugin: "tools", load: () => import("./ocr/OcrImage").then((m) => m.OcrImage) },
  { id: "base64", cat: "data", icon: "file", keywords: "base64 encode decode data-url", load: () => text().then((m) => m.Base64) },
  { id: "url", cat: "data", icon: "link", keywords: "url uri percent encode decode query", load: () => text().then((m) => m.Url) },
  { id: "entities", cat: "data", icon: "document", keywords: "html entities escape", load: () => text().then((m) => m.Entities) },
  { id: "json", cat: "data", icon: "document", keywords: "json format pretty minify validate", load: () => data().then((m) => m.Json) },
  { id: "csv", cat: "data", icon: "grid", keywords: "csv json tabel excel", load: () => data().then((m) => m.Csv) },
  { id: "jwt", cat: "security", icon: "info", keywords: "jwt token decode bearer", load: () => data().then((m) => m.Jwt) },
  { id: "regex", cat: "text", icon: "search", keywords: "regex regexp patroon match replace", load: () => data().then((m) => m.Regex) },
  { id: "case", cat: "text", icon: "rename", keywords: "case hoofdletters camel snake kebab slug", load: () => text().then((m) => m.Case) },
  { id: "lines", cat: "text", icon: "list", keywords: "regels sorteren dubbel uniek sort unique", load: () => text().then((m) => m.Lines) },
  { id: "stats", cat: "text", icon: "info", keywords: "tellen woorden tekens count words", load: () => text().then((m) => m.Stats) },
  { id: "diff", cat: "text", icon: "history", keywords: "diff vergelijken compare verschil", load: () => text().then((m) => m.Diff) },
  { id: "lorem", cat: "text", icon: "document", keywords: "lorem ipsum opvultekst placeholder", load: () => text().then((m) => m.Lorem) },
  { id: "hash", cat: "security", icon: "check", keywords: "hash md5 sha1 sha256 sha512 hmac checksum", load: () => sec().then((m) => m.Hash) },
  { id: "uuid", cat: "security", icon: "tag", keywords: "uuid guid ulid id", load: () => sec().then((m) => m.Uuid) },
  { id: "password", cat: "security", icon: "settings", keywords: "wachtwoord password generator", load: () => sec().then((m) => m.Password) },
  { id: "qr", cat: "security", icon: "grid", keywords: "qr code wifi", load: () => sec().then((m) => m.Qr) },
  { id: "barcode", cat: "security", icon: "grid", keywords: "barcode streepjescode code128 ean ean13 ean-13 label", load: () => import("./dev/Barcode").then((m) => m.Barcode) },
  { id: "time", cat: "numbers", icon: "history", keywords: "tijd unix epoch timestamp datum", load: () => num().then((m) => m.Time) },
  { id: "base", cat: "numbers", icon: "list", keywords: "binair hex octaal decimaal base radix", load: () => num().then((m) => m.Base) },
  { id: "color", cat: "numbers", icon: "image", keywords: "kleur color hex rgb hsl contrast", load: () => num().then((m) => m.Color) },
  { id: "contrast", cat: "numbers", icon: "image", keywords: "contrast wcag kleur toegankelijkheid a11y leesbaarheid aa aaa", load: () => import("./dev/Contrast").then((m) => m.Contrast) },
  { id: "ebook", cat: "convert", icon: "file", keywords: "ebook e-book epub fb2 kindle word docx markdown html tekst boek omzetten calibre pandoc", load: () => import("./convert/Ebook").then((m) => m.Ebook) },
  { id: "raster-svg", cat: "convert", icon: "image", keywords: "foto afbeelding naar svg vectoriseren vector trace potrace vtracer png jpg logo", load: () => import("./convert/RasterSvg").then((m) => m.RasterSvg) },
  { id: "image-colors", cat: "numbers", icon: "image", keywords: "kleuren palet afbeelding foto kleur hex huisstijl", load: () => import("./convert/ImageColors").then((m) => m.ImageColors) },
  { id: "subnet", cat: "network", icon: "share", keywords: "ip ipv4 subnet cidr netmask", load: () => num().then((m) => m.Subnet) },
  { id: "chmod", cat: "network", icon: "settings", keywords: "chmod rechten permissions linux", load: () => num().then((m) => m.Chmod) },
  // Meer uit IT-Tools (dev/MoreTools.tsx)
  { id: "totp", cat: "security", icon: "keyboard", keywords: "totp otp 2fa authenticator code tweestaps", load: () => more().then((m) => m.Totp) },
  { id: "basicauth", cat: "security", icon: "user", keywords: "basic auth authorization header http", load: () => more().then((m) => m.BasicAuth) },
  { id: "bits", cat: "data", icon: "list", keywords: "binair binary hex ascii unicode codepunt tekst", load: () => more().then((m) => m.TextBits) },
  { id: "yaml", cat: "data", icon: "document", keywords: "yaml yml json omzetten", load: () => more().then((m) => m.Yaml) },
  { id: "toml", cat: "data", icon: "document", keywords: "toml json omzetten config cargo pyproject", load: () => import("./dev/Toml").then((m) => m.Toml) },
  { id: "markdown", cat: "data", icon: "document", keywords: "markdown md html omzetten voorbeeld preview", load: () => import("./dev/Markdown").then((m) => m.Markdown) },
  { id: "xml", cat: "data", icon: "document", keywords: "xml opmaken inspringen minify format", load: () => more().then((m) => m.Xml) },
  { id: "mime", cat: "data", icon: "file", keywords: "mime type content-type extensie", load: () => more().then((m) => m.Mime) },
  { id: "nato", cat: "text", icon: "language", keywords: "nato spellingsalfabet alfa bravo spellen", load: () => more().then((m) => m.Nato) },
  { id: "numeronym", cat: "text", icon: "language", keywords: "numeronym i18n k8s afkorting", load: () => import("./dev/TextTools2").then((m) => m.Numeronym) },
  { id: "obfuscate", cat: "text", icon: "settings", keywords: "verbergen obfuscate maskeren sterretjes geheim", load: () => import("./dev/TextTools2").then((m) => m.Obfuscate) },
  { id: "chars", cat: "text", icon: "search", keywords: "unicode teken code utf8 onzichtbaar zero width", load: () => import("./dev/TextTools2").then((m) => m.Chars) },
  { id: "calc", cat: "numbers", icon: "grid", keywords: "rekenmachine calculator som procent wortel", load: () => more().then((m) => m.Calc) },
  { id: "units", cat: "numbers", icon: "zoom-in", keywords: "eenheden omrekenen lengte gewicht temperatuur data snelheid oppervlakte inhoud", load: () => more().then((m) => m.Units) },
  { id: "dates", cat: "numbers", icon: "history", keywords: "datum verschil dagen weken werkdagen weeknummer optellen", load: () => more().then((m) => m.DateCalc) },
  { id: "cron", cat: "numbers", icon: "history", keywords: "cron crontab planning schema", load: () => more().then((m) => m.Cron) },
  { id: "roman", cat: "numbers", icon: "list", keywords: "romeinse cijfers roman", load: () => more().then((m) => m.Roman) },
  { id: "docker", cat: "network", icon: "archive", keywords: "docker run compose yaml container", load: () => more().then((m) => m.Docker) },
  { id: "ipv6", cat: "network", icon: "share", keywords: "ipv6 adres ula verkorten uitschrijven", load: () => more().then((m) => m.Ipv6) },
  { id: "mac", cat: "network", icon: "tag", keywords: "mac adres hardware willekeurig", load: () => more().then((m) => m.Mac) },
  { id: "http", cat: "network", icon: "info", keywords: "http status code 404 500", load: () => more().then((m) => m.HttpStatus) },
  { id: "jsondiff", cat: "data", icon: "list", keywords: "json vergelijken diff verschil compare", load: () => more3().then((m) => m.JsonDiff) },
  { id: "sql", cat: "data", icon: "list", keywords: "sql opmaken format formatter query mooi", load: () => more3().then((m) => m.SqlFormat) },
  { id: "useragent", cat: "network", icon: "info", keywords: "user-agent useragent browser toestel parser", load: () => more3().then((m) => m.UserAgentTool) },
  { id: "keycode", cat: "network", icon: "keyboard", keywords: "toets toetscode keycode key code event toetsenbord", load: () => more3().then((m) => m.KeyCodes) },
  { id: "pwstrength", cat: "security", icon: "warning", keywords: "wachtwoord sterkte password strength entropie", load: () => more3().then((m) => m.PasswordStrength) },
  { id: "percent", cat: "numbers", icon: "list", keywords: "percentage procent korting verandering", load: () => more3().then((m) => m.Percentage) },
  { id: "iban", cat: "numbers", icon: "check", keywords: "iban rekeningnummer bank controleren", load: () => more3().then((m) => m.Iban) },
  { id: "lists", cat: "text", icon: "list", keywords: "lijst lijsten vergelijken verschil doorsnede unie", load: () => more3().then((m) => m.ListCompareTool) },
  { id: "bcrypt", cat: "security", icon: "check", keywords: "bcrypt hash wachtwoord controleren verify blowfish $2b", load: () => more4().then((x) => x.Bcrypt) },
  { id: "encrypt", cat: "security", icon: "settings", keywords: "versleutelen ontsleutelen encrypt decrypt aes tekst geheim wachtwoord", load: () => more4().then((x) => x.Encrypt) },
  { id: "rsa", cat: "security", icon: "settings", keywords: "rsa sleutelpaar key pair publieke private pem genereren", load: () => more4().then((x) => x.Rsa) },
  { id: "bip39", cat: "security", icon: "list", keywords: "bip39 mnemonic geheugenzin seed wallet woorden passphrase", load: () => more4().then((x) => x.Bip39) },
  { id: "data-convert", cat: "data", icon: "document", keywords: "json yaml yml toml xml csv omzetten converteren dasel data bestand", load: () => more4().then((x) => x.DataConvert) },
  { id: "base64-file", cat: "data", icon: "file", keywords: "base64 bestand file data-url afbeelding omzetten", load: () => more4().then((x) => x.Base64File) },
  { id: "list-convert", cat: "text", icon: "list", keywords: "lijst omzetten list converter sorteren dubbels komma regels prefix", load: () => more5().then((x) => x.ListConvert) },
  { id: "url-parse", cat: "network", icon: "link", keywords: "url ontleden parser query parameters safelink outlook", load: () => more5().then((x) => x.UrlParse) },
  { id: "device", cat: "network", icon: "info", keywords: "apparaat device informatie scherm resolutie browser taal tijdzone", load: () => more5().then((x) => x.DeviceInfo) },
  { id: "meta-tags", cat: "network", icon: "document", keywords: "meta tags og open graph twitter seo html website", load: () => more5().then((x) => x.MetaTags) },
  { id: "svg-placeholder", cat: "numbers", icon: "image", keywords: "svg placeholder afbeelding opvul dummy grootte png", load: () => more5().then((x) => x.SvgPlaceholder) },
  { id: "camera", cat: "convert", icon: "image", keywords: "camera webcam foto video opnemen recorder", load: () => more5().then((x) => x.Camera) },
  { id: "git", cat: "network", icon: "list", keywords: "git spiekbrief cheatsheet commando's commit branch", load: () => more5().then((x) => x.GitCheat) },
  { id: "regex-cheat", cat: "text", icon: "search", keywords: "regex spiekbrief cheatsheet reguliere expressie", load: () => more5().then((x) => x.RegexCheat) },
  { id: "random-port", cat: "network", icon: "share", keywords: "poort willekeurig random port vrij", load: () => more5().then((x) => x.RandomPort) },
  { id: "email-normalize", cat: "text", icon: "user", keywords: "e-mail normaliseren gmail punten plus label dubbel", load: () => more5().then((x) => x.EmailNormalize) },
  { id: "ipv4-convert", cat: "network", icon: "share", keywords: "ipv4 adres omzetten decimaal hex binair ipv6", load: () => more5().then((x) => x.Ipv4Convert) },
  { id: "ipv4-range", cat: "network", icon: "share", keywords: "ipv4 bereik range cidr subnetten uitbreiden", load: () => more5().then((x) => x.Ipv4Range) },
  { id: "eta", cat: "numbers", icon: "history", keywords: "eta resterende tijd klaar voortgang hoe lang nog", load: () => more5().then((x) => x.Eta) },
  { id: "stopwatch", cat: "numbers", icon: "history", keywords: "stopwatch chronometer tijd meten rondetijden", load: () => more5().then((x) => x.Stopwatch) },
  { id: "emoji", cat: "text", icon: "star", keywords: "emoji zoeken kopieren smiley picker", load: () => more5().then((x) => x.EmojiPicker) },
  { id: "ascii-art", cat: "text", icon: "document", keywords: "ascii art tekst grote letters banner figlet", load: () => more5().then((x) => x.AsciiArt) },
  { id: "phone", cat: "numbers", icon: "info", keywords: "telefoonnummer telefoon gsm e164 internationaal parser", load: () => more5().then((x) => x.PhoneParse) },
  { id: "html-editor", cat: "text", icon: "rename", keywords: "html editor wysiwyg opmaak vet cursief", load: () => more5().then((x) => x.HtmlEditor) },
  { id: "benchmark", cat: "numbers", icon: "list", keywords: "benchmark metingen vergelijken gemiddelde mediaan", load: () => more5().then((x) => x.Benchmark) },
  { id: "vcard-csv", cat: "convert", icon: "user", keywords: "vcard vcf contacten csv excel omzetten adresboek", load: () => more4().then((x) => x.VcardCsv) },
];

export function findTool(id: string): ToolDef | undefined {
  return TOOLS.find((x) => x.id === id);
}
