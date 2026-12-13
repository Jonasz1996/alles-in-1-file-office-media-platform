// Het register van acties op een selectie (de selectiebalk, het contextmenu, het menu ⋯ en de
// sneltoetsen gebruiken allemaal dit). Een actie zegt zelf of hij zichtbaar is en kan (met de
// reden als het niet kan), voor de hele selectie: de rechten van nodeActions() van elke node
// samen. Groepen: openen, bewerken, delen, info, omzetten (fase 4: Downloaden als PDF; fase 10
// meer) en prullenbak. registerAction() voegt er een toe (fase 10). Teksten gaan pas bij het
// tonen door t(): nooit op moduleniveau.
//
// De haken van office (fase 4, van O0): "Bewerken" (E) en "Downloaden als PDF". Wanneer ze er
// zijn, zeggen office/actions.ts (O2) en office/pdf.ts (O3), met de status van de server: zonder
// office zijn ze er niet, precies zoals fase 3.
//
// De haak van media (fase 5, van M0): "Als bibliotheek gebruiken" op één eigen map, als media aan
// staat en die map nog geen bibliotheek is. De dialoog (het soort kiezen) is van M2
// (media/NewLibraryDialog.tsx) en laadt pas bij het kiezen. Zonder media is hij er niet.

import { api, type FileNode } from "../api";
import { errorText, loadAreas, type MessageKey, t } from "../i18n";
import { libraryOn, type MediaOn, mediaStatus } from "../media";
import { canEdit, openEditor } from "../office/actions";
import { officeStatus } from "../office/api";
import { canPdf, downloadPdf } from "../office/pdf";
import type { HookState } from "../office/types";
import { isFavorite, setFavorite, subscribeFavorites } from "../favorites/store";
import { pluginOn } from "../plugins";
import { editorFor } from "../tools/editors";
import { canWrite, isShared, MAX_MULTI_SHARE, nodeActions, permissionOf } from "../sharing";
import type { IconName } from "../ui/Icon";
import type { Combo } from "../ui/keys";
import type { MenuItem } from "../ui/menu";
import { nodeHref } from "../links";
import { navigate } from "../router";
import { pdfTarget } from "./pdfOpen";
import { toast } from "../ui/toast";
import type { Clip } from "./clipboard";

export type ActionGroup = "open" | "edit" | "share" | "info" | "convert" | "trash";

/** De volgorde van de groepen in een menu; "convert" (omzetten): PDF (fase 4), meer in fase 10. */
export const GROUPS: readonly ActionGroup[] = ["open", "edit", "share", "info", "convert", "trash"];

export interface Availability {
  visible: boolean;
  enabled: boolean;
  /** Waarom het niet kan (bij enabled false) */
  reason?: string;
}

/** Wat een actie over de omgeving moet weten. */
export interface ActionEnv {
  /** De map die open staat */
  folder: FileNode | null;
  clip: Clip | null;
  /** De ingelogde gebruiker */
  me: string | null;
  guest: boolean;
}

/** Wat de pagina doet als een actie loopt (Files.tsx vult dit in). */
export interface BrowserUi {
  open(node: FileNode): void;
  download(nodes: readonly FileNode[]): void;
  rename(node: FileNode): void;
  cut(nodes: readonly FileNode[]): void;
  copy(nodes: readonly FileNode[]): void;
  paste(): void;
  move(nodes: readonly FileNode[]): void;
  copyTo(nodes: readonly FileNode[]): void;
  tags(node: FileNode): void;
  share(nodes: readonly FileNode[]): void;
  versions(node: FileNode): void;
  addToAlbum(nodes: readonly FileNode[]): void;
  /** Een archief uitpakken in een map die je kiest */
  extractTo(node: FileNode): void;
  /** Een foto of video met AI laten vergroten (de dialoog laadt pas bij het kiezen) */
  upscale(node: FileNode): void;
  trash(nodes: readonly FileNode[]): void;
}

export interface ActionContext extends ActionEnv {
  ui: BrowserUi;
}

export interface BrowserAction {
  id: string;
  /** De tekst (een sleutel; t() pas bij het tonen), eventueel per selectie */
  labelKey: MessageKey | ((sel: readonly FileNode[]) => MessageKey);
  icon?: IconName;
  group: ActionGroup;
  shortcut?: Combo | readonly Combo[];
  danger?: boolean;
  /** Werkt ook zonder selectie (op de map zelf), zoals plakken */
  withoutSelection?: boolean;
  when(sel: readonly FileNode[], folder: FileNode | null, env: ActionEnv): Availability;
  run(sel: readonly FileNode[], ctx: ActionContext): void | Promise<void>;
}

/** Hooguit zoveel items in één keer delen (ShareDialog nodes=): dezelfde grens als de dialoog. */
export const MAX_SHARE = MAX_MULTI_SHARE;

/** Wat Sport kan lezen: GPX, TCX (ook met gzip) en een zip met een export. */
const SPORT_FILE = /\.(gpx|tcx)(\.gz)?$|\.zip$/i;

/** De PDF-tools (/tools): PDF's, en afbeeldingen (die worden een PDF). */
const PDF_FILE = /\.pdf$/i;
/** Wat de printserver zonder omzetten kan printen (PRINTABLE in app/routers/printserver.py). */
const PRINT_MIME = /^(application\/(pdf|postscript)|text\/plain|image\/(jpeg|png|gif|tiff|bmp|pwg-raster|urf))$/i;
function printableFile(n: FileNode): boolean {
  return PRINT_MIME.test((n.mime ?? "").split(";")[0].trim());
}
/** Vertalen (/tools/translate): tekst en ondertitels. */
const TRANSLATE_FILE = /\.(txt|md|srt|vtt|docx|odt|pdf)$/i;
/** Inzichten (plugin): een tabel als bron. */
const DATASET_FILE = /\.(csv|tsv|xlsx)$/i;
const IMAGE_FILE = /\.(jpe?g|png|webp|avif|gif|bmp|tiff?|heic|heif)$/i;
// Afbeeldingen omzetten kan ook deze (JPEG XL via de mediaworker, de rest met Pillow)
const CONVERT_IMAGE_FILE = /\.(jpe?g|png|webp|avif|gif|bmp|tiff?|heic|heif|jxl|jp2|tga|qoi|ppm|icns)$/i;
// Audio en video die Tools → Converteren kan omzetten (/tools/media)
const MEDIA_CONVERT_FILE = /\.(mp4|m4v|mov|mkv|webm|avi|wmv|asf|flv|mpe?g|ts|m2ts|3gp|ogv|mp3|m4a|aac|ogg|oga|opus|flac|wav|wma)$/i;
/** Wat de office-conversie kan omzetten (api/app/routers/office_saveas.py GROUPS) */
const DOC_FILE = /\.(docx|doc|odt|rtf|docm|txt|xlsx|xls|ods|xlsm|csv|pptx|ppt|odp|pptm)$/i;
/** Archieven die de server kan uitpakken (api/app/routers/archive_tools.py) */
const ARCHIVE_FILE = /\.(zip|7z|rar|tar|tgz|tbz2?|txz|tzst|tar\.(gz|bz2|xz|zst))$/i;

/** Een archief-actie op de server; klaar of mislukt als melding. */
async function archiveCall(path: string, body: unknown): Promise<void> {
  try {
    const made = await api.request<FileNode>("POST", `/api/v1/tools/archive/${path}`, body);
    toast(t(path === "extract" ? "browser.actions.extracted" : "browser.actions.packed", { name: made.name }));
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

const HIDDEN: Availability = { visible: false, enabled: false };
const OK: Availability = { visible: true, enabled: true };

function no(reason: string): Availability {
  return { visible: true, enabled: false, reason };
}

/** De gedeelde map (of het gedeelde bestand) zelf: de server geeft dan geen ouder. */
export function isShareRoot(node: FileNode): boolean {
  return isShared(node) && node.parent_id === null;
}

type Right = keyof ReturnType<typeof nodeActions>;

/** Mag het voor elke node in de selectie? */
export function allowed(sel: readonly FileNode[], right: Right): boolean {
  return sel.length > 0 && sel.every((n) => n.kind !== "album" && nodeActions(n, isShareRoot(n))[right]);
}

/** Waarom wijzigen (hernoemen, verplaatsen, weggooien) niet kan voor deze selectie. */
function changeReason(sel: readonly FileNode[]): string {
  if (sel.some((n) => isShareRoot(n) && permissionOf(n) === "write")) return t("browser.reasons.shareRoot");
  return t("browser.reasons.readOnly");
}

function single(sel: readonly FileNode[]): boolean {
  return sel.length === 1;
}

/** Wat de upscaler kan vergroten (arr_upscale.IMAGE_OUT en VIDEO_EXT) */
const UPSCALE_FILE = /\.(jpe?g|png|webp|bmp|tiff?|mkv|mp4|m4v|mov|avi|webm|ts|m2ts|wmv|mpe?g)$/i;

function isMedia(node: FileNode): boolean {
  const mime = node.mime ?? "";
  return node.kind === "file" && (mime.startsWith("image/") || mime.startsWith("video/"));
}

/** De haak van media: één map van jezelf (geen gast), media aan, en nog geen bibliotheek. Een
 * bibliotheek binnen een andere (of eromheen) weigert de server (M2). */
export function libraryHook(sel: readonly FileNode[], env: ActionEnv, status: MediaOn | null): Availability {
  if (!status || env.guest || !single(sel)) return HIDDEN;
  const folder = sel[0];
  if (folder.kind !== "dir" || permissionOf(folder) !== "owner") return HIDDEN;
  const lib = libraryOn(status, folder.id);
  return lib ? no(t("browser.media.reasons.already", { name: lib.name })) : OK;
}

/** Een haak van office als beschikbaarheid: de reden in de woorden van Bestanden. */
function hook(state: HookState): Availability {
  if (!state.visible) return HIDDEN;
  return state.reason ? no(t(`browser.office.reasons.${state.reason}`)) : OK;
}

const BUILT_IN: BrowserAction[] = [
  {
    id: "open",
    labelKey: "browser.actions.open",
    group: "open",
    shortcut: "enter",
    when: (sel) => (single(sel) ? OK : HIDDEN),
    run: (sel, ctx) => ctx.ui.open(sel[0]),
  },
  {
    // Een PDF opent met een klik meteen in een editor (pdfOpen.ts, bug 13): het voorbeeld (de
    // viewer) blijft hier
    id: "preview",
    labelKey: "browser.actions.preview",
    icon: "pdf",
    group: "open",
    when: (sel, _folder, env) =>
      single(sel) && pdfTarget(sel[0], env.guest) ? OK : HIDDEN,
    run: (sel) => navigate(nodeHref(sel[0])),
  },
  {
    // Office (fase 4): in de editor openen (een eigen pagina, /bewerken/<id>)
    id: "edit",
    labelKey: "browser.office.edit",
    icon: "document",
    group: "open",
    shortcut: "e",
    when: (sel) => (single(sel) ? hook(canEdit(sel[0], officeStatus.get())) : HIDDEN),
    run: (sel) => openEditor(sel[0]),
  },
  {
    id: "download",
    labelKey: (sel) => (single(sel) && sel[0].kind === "file" ? "browser.actions.download" : "browser.actions.downloadZip"),
    icon: "download",
    group: "open",
    shortcut: "d",
    when: (sel) => (sel.length === 0 ? HIDDEN : sel.some((n) => n.kind === "album") ? HIDDEN : OK),
    run: (sel, ctx) => ctx.ui.download(sel),
  },
  {
    // Archieven: de selectie als zip-bestand in Bestanden (naast Downloaden als zip)
    id: "pack",
    labelKey: "browser.actions.pack",
    icon: "archive",
    group: "open",
    when: (sel, _folder, env) => !pluginOn("tools") ? HIDDEN : (!env.guest && sel.length > 0 && sel.length <= 10_000 ? OK : HIDDEN),
    run: (sel) => archiveCall("pack", { ids: sel.map((n) => n.id) }),
  },
  {
    // Dezelfde selectie, met een eigen naam en formaat (7z, tar, tar.gz)
    id: "packAs",
    labelKey: "browser.actions.packAs",
    icon: "archive",
    group: "open",
    when: (sel, _folder, env) => (!env.guest && sel.length > 0 && sel.length <= 10_000 ? OK : HIDDEN),
    run: (sel) => import("./archive").then((m) => m.packAs(sel)),
  },
  {
    id: "rename",
    labelKey: "browser.actions.rename",
    icon: "rename",
    group: "edit",
    shortcut: "f2",
    when: (sel) => (!single(sel) ? HIDDEN : allowed(sel, "rename") ? OK : no(changeReason(sel))),
    run: (sel, ctx) => ctx.ui.rename(sel[0]),
  },
  {
    id: "cut",
    labelKey: "browser.actions.cut",
    group: "edit",
    shortcut: "mod+x",
    when: (sel) => (sel.length === 0 ? HIDDEN : allowed(sel, "move") ? OK : no(changeReason(sel))),
    run: (sel, ctx) => ctx.ui.cut(sel),
  },
  {
    id: "copy",
    labelKey: "browser.actions.copy",
    icon: "copy",
    group: "edit",
    shortcut: "mod+c",
    when: (sel) => (sel.length === 0 || sel.some((n) => n.kind === "album") ? HIDDEN : OK),
    run: (sel, ctx) => ctx.ui.copy(sel),
  },
  {
    id: "paste",
    labelKey: "browser.actions.paste",
    group: "edit",
    shortcut: "mod+v",
    withoutSelection: true,
    when: (_sel, folder, env) => {
      if (!env.clip || !folder) return HIDDEN;
      return canWrite(permissionOf(folder)) ? OK : no(t("browser.reasons.readOnly"));
    },
    run: (_sel, ctx) => ctx.ui.paste(),
  },
  {
    id: "move",
    labelKey: "browser.actions.move",
    icon: "move",
    group: "edit",
    shortcut: "m",
    when: (sel) => (sel.length === 0 ? HIDDEN : allowed(sel, "move") ? OK : no(changeReason(sel))),
    run: (sel, ctx) => ctx.ui.move(sel),
  },
  {
    id: "copyTo",
    labelKey: "browser.actions.copyTo",
    icon: "copy",
    group: "edit",
    shortcut: "shift+m",
    when: (sel) => (sel.length === 0 || sel.some((n) => n.kind === "album") ? HIDDEN : OK),
    run: (sel, ctx) => ctx.ui.copyTo(sel),
  },
  {
    id: "tags",
    labelKey: "browser.actions.tags",
    icon: "tag",
    group: "edit",
    shortcut: "t",
    when: (sel) => (single(sel) && sel[0].kind !== "album" ? OK : HIDDEN),
    run: (sel, ctx) => ctx.ui.tags(sel[0]),
  },
  {
    id: "share",
    labelKey: "browser.actions.share",
    icon: "share",
    group: "share",
    shortcut: "s",
    when: (sel, _folder, env) => {
      if (sel.length === 0 || env.guest || !allowed(sel, "share")) return HIDDEN;
      if (sel.length > MAX_SHARE) return no(t("browser.reasons.shareTooMany", { max: MAX_SHARE }));
      return OK;
    },
    run: (sel, ctx) => ctx.ui.share(sel),
  },
  {
    id: "addToAlbum",
    labelKey: "browser.actions.addToAlbum",
    icon: "album",
    group: "share",
    shortcut: "shift+a",
    when: (sel, _folder, env) => {
      if (sel.length === 0 || env.guest) return HIDDEN;
      if (!sel.every((n) => permissionOf(n) === "owner")) return HIDDEN;
      return sel.every(isMedia) ? OK : no(t("browser.reasons.notMedia"));
    },
    run: (sel, ctx) => ctx.ui.addToAlbum(sel),
  },
  {
    // Media (fase 5): de map als bibliotheek (de dialoog van M2). Geen sneltoets
    id: "library",
    labelKey: "browser.media.useAsLibrary",
    icon: "video",
    group: "share",
    when: (sel, _folder, env) => libraryHook(sel, env, mediaStatus.get()),
    run: async (sel) => {
      try {
        const [m] = await Promise.all([import("../media/NewLibraryDialog"), loadAreas(["media"])]);
        m.openNewLibraryDialog(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Virusscan op aanvraag (plugin virusscan): dit bestand, of alles onder deze map. Eigen chunk
    id: "virusscan",
    labelKey: "browser.actions.virusscan",
    icon: "shield",
    group: "info",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("virusscan") && single(sel) && (sel[0].kind === "file" || sel[0].kind === "dir") ? OK : HIDDEN,
    run: async (sel) => {
      try {
        const m = await import("./VirusScan");
        m.openVirusScan(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Opslag (plugin blobinfo, Jonas 7-12): de blobs van een bestand of map, met grootte en
    // aantal kopieën. Eigen chunk met eigen woordenboek
    id: "blobInfo",
    labelKey: "browser.actions.blobInfo",
    icon: "info",
    group: "info",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("blobinfo") && single(sel) && (sel[0].kind === "file" || sel[0].kind === "dir") ? OK : HIDDEN,
    run: async (sel) => {
      try {
        const m = await import("../blobinfo/BlobInfoDialog");
        await m.openBlobInfo(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Delen via NAS (plugin nas-shares): een eigen map als SMB/NFS-share met het verbindingspad.
    // Alleen de eigenaar; eigen chunk met eigen woordenboek
    id: "nasShare",
    labelKey: "browser.actions.nasShare",
    icon: "share",
    group: "share",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("nas-shares") && single(sel) && sel[0].kind === "dir" && permissionOf(sel[0]) === "owner"
        ? OK
        : HIDDEN,
    run: async (sel) => {
      try {
        const m = await import("../nasshare/NasShareDialog");
        await m.openNasShare(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    id: "versions",
    labelKey: "browser.actions.versions",
    icon: "history",
    group: "info",
    shortcut: "v",
    when: (sel) => (single(sel) && sel[0].kind === "file" ? OK : HIDDEN),
    run: (sel, ctx) => ctx.ui.versions(sel[0]),
  },
  {
    // Favorieten (BACKLOG punt 25): een ster bij één eigen map of bestand. Pas zichtbaar als de
    // lijst geladen is (Files.tsx laadt hem), zodat de tekst klopt. Geen sneltoets
    id: "favorite",
    labelKey: (sel) => (single(sel) && isFavorite(sel[0].id) ? "browser.actions.unfavorite" : "browser.actions.favorite"),
    icon: "star",
    group: "info",
    when: (sel, _folder, env) =>
      single(sel) && !env.guest && sel[0].kind !== "album" && permissionOf(sel[0]) === "owner" && isFavorite(sel[0].id) !== null
        ? OK
        : HIDDEN,
    run: async (sel) => {
      const node = sel[0];
      const on = !isFavorite(node.id);
      try {
        await setFavorite(node.id, on);
        toast(t(on ? "browser.favorite.added" : "browser.favorite.removed", { name: node.name }));
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Opmerkingen (BACKLOG punt 33): een gesprekje onder één map of bestand, voor wie het ziet.
    // De dialoog staat in een eigen chunk. Sneltoets C (BACKLOG punt 57)
    id: "comments",
    labelKey: "browser.actions.comments",
    icon: "comment",
    group: "info",
    shortcut: "c",
    when: (sel) => (single(sel) && sel[0].kind !== "album" ? OK : HIDDEN),
    run: async (sel) => {
      try {
        const [m] = await Promise.all([import("../comments/CommentsDialog"), loadAreas(["comments"])]);
        m.openCommentsDialog(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Activiteit (BACKLOG punt 57): wie wat deed in de gekozen map, of anders in de map die open
    // staat. Sneltoets A
    id: "activity",
    labelKey: "browser.actions.activity",
    icon: "history",
    group: "info",
    shortcut: "a",
    withoutSelection: true,
    when: (sel, folder) => (activityFolder(sel, folder) ? OK : HIDDEN),
    run: (sel, ctx) => {
      const target = activityFolder(sel, ctx.folder);
      if (target) navigate(`/activiteit?map=${encodeURIComponent(target.id)}`);
    },
  },
  {
    // Omzetten (fase 10): documenten via de office-conversie, naast het origineel
    id: "convertDocs",
    labelKey: "browser.actions.convertDocs",
    icon: "document",
    group: "convert",
    when: (sel, _folder, env) =>
      !env.guest && sel.length > 0 && sel.length <= 200 && sel.every((n) => n.kind === "file" && DOC_FILE.test(n.name)) ? OK : HIDDEN,
    run: (sel) => navigate(`/tools/document?ids=${encodeURIComponent(sel.map((n) => n.id).join(","))}`),
  },
  {
    // Office (fase 4): de omgezette PDF downloaden (Keuze 26)
    id: "pdf",
    labelKey: "browser.office.pdf",
    icon: "pdf",
    group: "convert",
    when: (sel) => (single(sel) ? hook(canPdf(sel[0], officeStatus.get())) : HIDDEN),
    run: async (sel) => {
      try {
        await downloadPdf(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // AI-vergroten op de RTX 3060 Ti (api/app/routers/arr_upscale.py): een foto of video in de rij
    id: "upscale",
    labelKey: "browser.actions.upscale",
    icon: "image",
    group: "convert",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("upscale") && single(sel) && sel[0].kind === "file" && UPSCALE_FILE.test(sel[0].name) && canWrite(permissionOf(sel[0])) ? OK : HIDDEN,
    run: (sel, ctx) => ctx.ui.upscale(sel[0]),
  },
  {
    // Sport: eigen GPX-, TCX- of zipbestanden als activiteiten importeren (de Strava-vervanger)
    id: "sport",
    labelKey: "browser.actions.sport",
    icon: "upload",
    group: "convert",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("sport") && sel.length > 0 && sel.every((n) => n.kind === "file" && permissionOf(n) === "owner" && SPORT_FILE.test(n.name))
        ? OK
        : HIDDEN,
    run: async (sel) => {
      try {
        // Lazy: Sport hoort niet in de route Bestanden (het budget)
        const [{ importFiles }] = await Promise.all([import("../sport/api"), loadAreas(["sport"])]);
        const results = await importFiles(sel.map((n) => n.id));
        const n = (s: string) => results.filter((r) => r.status === s).length;
        toast(t("sport.import.new", { n: n("new") }), n("error") ? { kind: "error" } : undefined);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Tools: de PDF-tools met deze bestanden (samenvoegen bij meer dan één, afbeeldingen naar PDF)
    id: "pdfTools",
    labelKey: "browser.actions.pdfTools",
    icon: "pdf",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN :
      sel.length > 0 &&
      sel.length <= 100 &&
      sel.every((n) => n.kind === "file") &&
      (sel.every((n) => PDF_FILE.test(n.name)) || sel.every((n) => IMAGE_FILE.test(n.name) || PDF_FILE.test(n.name)))
        ? OK
        : HIDDEN,
    run: (sel) => {
      const ids = encodeURIComponent(sel.map((n) => n.id).join(","));
      const allPdf = sel.every((n) => PDF_FILE.test(n.name));
      const tool = allPdf ? (sel.length > 1 ? "pdf-merge" : "pdf-pages") : sel.every((n) => IMAGE_FILE.test(n.name)) ? "pdf-images" : "pdf-merge";
      navigate(`/tools/${tool}?ids=${ids}`);
    },
  },
  {
    // Ondertekenen (plugin ondertekenen): deze PDF met de eID of een getekende handtekening
    id: "sign",
    labelKey: "browser.actions.sign",
    icon: "rename",
    group: "convert",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("ondertekenen") && single(sel) && sel[0].kind === "file" && PDF_FILE.test(sel[0].name) ? OK : HIDDEN,
    run: (sel) => navigate(`/ondertekenen?bestand=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // Afdrukken (plugin printserver): PDF, afbeeldingen, tekst of PostScript naar een printer.
    // Eigen chunk met het woordenboek printers
    id: "print",
    labelKey: "browser.actions.print",
    icon: "printer",
    group: "convert",
    when: (sel, _folder, env) =>
      !env.guest && pluginOn("printserver") && single(sel) && sel[0].kind === "file" && printableFile(sel[0]) ? OK : HIDDEN,
    run: async (sel) => {
      try {
        const m = await import("../printers/PrintDialog");
        await m.openPrint(sel[0]);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      }
    },
  },
  {
    // Omzetten (fase 10): afbeeldingen naar een ander formaat, kleiner, zonder locatie
    id: "convertImages",
    labelKey: "browser.actions.convertImages",
    icon: "image",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN :
      sel.length > 0 && sel.length <= 500 && sel.every((n) => n.kind === "file" && CONVERT_IMAGE_FILE.test(n.name)) ? OK : HIDDEN,
    run: (sel) => navigate(`/tools/image?ids=${encodeURIComponent(sel.map((n) => n.id).join(","))}`),
  },
  {
    // Tools → Converteren: audio en video omzetten (de mediaworker, /tools/media)
    id: "convertMedia",
    labelKey: "browser.actions.convertMedia",
    icon: "video",
    group: "convert",
    when: (sel, _folder, env) => !pluginOn("tools") || env.guest ? HIDDEN :
      sel.length > 0 && sel.length <= 50 && sel.every((n) => n.kind === "file" && MEDIA_CONVERT_FILE.test(n.name)) ? OK : HIDDEN,
    run: (sel) => navigate(`/tools/media?ids=${encodeURIComponent(sel.map((n) => n.id).join(","))}`),
  },
  {
    // Tools: de tekst van één afbeelding herkennen (de mediaworker, /tools/ocr-image)
    id: "ocrImage",
    labelKey: "browser.actions.ocrImage",
    icon: "search",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN : (single(sel) && sel[0].kind === "file" && IMAGE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/ocr-image?ids=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // Tools: camera, datum en plek van één foto (/tools/image-info)
    id: "imageInfo",
    labelKey: "browser.actions.imageInfo",
    icon: "info",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN : (single(sel) && sel[0].kind === "file" && IMAGE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/image-info?ids=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // Tools: 2 tot 20 afbeeldingen als collage (/tools/collage)
    id: "collage",
    labelKey: "browser.actions.collage",
    icon: "image",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN : (sel.length >= 2 && sel.length <= 20 && sel.every((n) => n.kind === "file" && IMAGE_FILE.test(n.name)) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/collage?ids=${encodeURIComponent(sel.map((n) => n.id).join(","))}`),
  },
  {
    // Tools: één afbeelding naar een favicon-pakket (/tools/favicon)
    id: "favicon",
    labelKey: "browser.actions.favicon",
    icon: "image",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN : (single(sel) && sel[0].kind === "file" && IMAGE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/favicon?ids=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // Archieven (fase 10): uitpakken in een nieuwe map naast het archief
    id: "extract",
    labelKey: "browser.actions.extract",
    icon: "folder",
    group: "convert",
    when: (sel, _folder, env) => !pluginOn("tools") ? HIDDEN : (!env.guest && single(sel) && sel[0].kind === "file" && ARCHIVE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => archiveCall("extract", { id: sel[0].id }),
  },
  {
    // Uitpakken in een map die je kiest (de kiezer van verplaatsen)
    id: "extractTo",
    labelKey: "browser.actions.extractTo",
    icon: "folder",
    group: "convert",
    when: (sel, _folder, env) => !pluginOn("tools") ? HIDDEN : (!env.guest && single(sel) && sel[0].kind === "file" && ARCHIVE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel, ctx) => ctx.ui.extractTo(sel[0]),
  },
  {
    // Tools: een tekst of ondertitel vertalen (opslaan naast het origineel kan daar)
    id: "translate",
    labelKey: "browser.actions.translate",
    icon: "language",
    group: "convert",
    when: (sel) => !pluginOn("tools") ? HIDDEN : (single(sel) && sel[0].kind === "file" && TRANSLATE_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/translate?id=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // Inzichten (plugin): een CSV- of Excel-bestand als bron, in een nieuw eigen dashboard
    id: "insights",
    labelKey: "browser.actions.insights",
    icon: "grid",
    group: "convert",
    when: (sel, _folder, env) => (!env.guest && pluginOn("inzichten") && single(sel) && sel[0].kind === "file" && DATASET_FILE.test(sel[0].name) ? OK : HIDDEN),
    run: (sel) => navigate(`/inzichten?bron=${encodeURIComponent(sel[0].id)}`),
  },
  {
    // De editors in de browser (plugins, tools/editors.ts): de eerste die dit bestand opent en
    // aan staat, op /tools/<id>?ids=<id>. Video monteren, Tekenen, Tekstverwerker, Rekenblad, …
    id: "editIn",
    labelKey: (sel) => `browser.actions.editIn.${sel[0] ? editorFor(sel[0].name, pluginOn) ?? "video-edit" : "video-edit"}` as MessageKey,
    icon: "rename",
    group: "convert",
    when: (sel, _folder, env) => (!env.guest && single(sel) && sel[0].kind === "file" && editorFor(sel[0].name, pluginOn) ? OK : HIDDEN),
    run: (sel) => navigate(`/tools/${editorFor(sel[0].name, pluginOn)}?ids=${encodeURIComponent(sel[0].id)}`),
  },
  {
    id: "trash",
    labelKey: "browser.actions.trash",
    icon: "trash",
    group: "trash",
    danger: true,
    shortcut: ["delete", "mod+backspace"],
    when: (sel) => (sel.length === 0 ? HIDDEN : allowed(sel, "trash") ? OK : no(changeReason(sel))),
    run: (sel, ctx) => ctx.ui.trash(sel),
  },
];

const registry: BrowserAction[] = [...BUILT_IN];
const listeners = new Set<() => void>();
let version = 0;

// Een andere status van office (aan, uit, weg): de haken hierboven veranderen mee, dus wie het
// register toont, tekent opnieuw
officeStatus.subscribe(() => {
  version++;
  for (const l of [...listeners]) l();
});
// En voor de favorieten (BACKLOG punt 25): de lijst geladen of een ster erbij of eraf
subscribeFavorites(() => {
  version++;
  for (const l of [...listeners]) l();
});
// Hetzelfde voor media (fase 5): aan, uit, of een nieuwe bibliotheek
mediaStatus.subscribe(() => {
  version++;
  for (const l of [...listeners]) l();
});

/** Een actie erbij (fase 10: omzetten); geeft de functie om hem weer weg te halen. */
export function registerAction(action: BrowserAction): () => void {
  if (registry.some((a) => a.id === action.id)) throw new Error(`actie ${action.id} bestaat al`);
  registry.push(action);
  version++;
  for (const l of [...listeners]) l();
  return () => {
    const i = registry.indexOf(action);
    if (i >= 0) registry.splice(i, 1);
    version++;
    for (const l of [...listeners]) l();
  };
}

export function subscribeActions(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

export function actionsVersion(): number {
  return version;
}

/** Alle acties, op groep (in de volgorde van GROUPS) en daarbinnen in volgorde van registratie. */
export function browserActions(): readonly BrowserAction[] {
  return [...registry].sort((a, b) => GROUPS.indexOf(a.group) - GROUPS.indexOf(b.group));
}

/** De map voor Activiteit: een gekozen map, anders de map die open staat (geen album). */
export function activityFolder(sel: readonly FileNode[], folder: FileNode | null): FileNode | null {
  if (sel.length === 1 && sel[0].kind === "dir") return sel[0];
  if (sel.length > 1) return null;
  return folder && folder.kind === "dir" ? folder : null;
}

export function findAction(id: string): BrowserAction | undefined {
  return registry.find((a) => a.id === id);
}

/** De tekst van een actie voor deze selectie. */
export function actionLabel(action: BrowserAction, sel: readonly FileNode[]): string {
  return t(typeof action.labelKey === "function" ? action.labelKey(sel) : action.labelKey);
}

export function firstCombo(action: BrowserAction): Combo | undefined {
  const c = action.shortcut;
  return typeof c === "string" ? c : c?.[0];
}

/** Of een actie kan en zichtbaar is voor deze selectie (een leeg resultaat zonder selectie,
 * tenzij de actie ook zonder selectie werkt). */
export function availability(action: BrowserAction, sel: readonly FileNode[], env: ActionEnv): Availability {
  if (sel.length === 0 && !action.withoutSelection) return HIDDEN;
  return action.when(sel, env.folder, env);
}

/**
 * De menu-items voor een selectie: alleen wat zichtbaar is, met een scheidingslijn tussen de
 * groepen; wat niet kan, uitgeschakeld met de reden. run(action) doet de actie.
 */
export function actionMenuItems(
  sel: readonly FileNode[],
  env: ActionEnv,
  run: (action: BrowserAction) => void,
): MenuItem[] {
  const items: MenuItem[] = [];
  let group: ActionGroup | null = null;
  for (const action of browserActions()) {
    const a = availability(action, sel, env);
    if (!a.visible) continue;
    items.push({
      id: action.id,
      label: actionLabel(action, sel),
      icon: action.icon,
      shortcut: firstCombo(action),
      disabled: !a.enabled,
      reason: a.reason,
      danger: action.danger,
      separatorBefore: group !== null && group !== action.group,
      onSelect: () => run(action),
    });
    group = action.group;
  }
  return items;
}
