// Bibliotheken in de web-app (fase 5, M2): pure hulp voor de pagina's onder /media en de
// dialoog "Als bibliotheek gebruiken". Welke soorten en sorteringen er zijn, wat er in het adres
// staat (?sort=, ?type=), welke live gebeurtenissen een pagina opnieuw laten laden, en de korte
// teksten over sporen en de analyse. Zonder React, zodat vitest het kan testen.

import type { FileNode } from "../api";
import { permissionOf } from "../sharing";
import type { IconName } from "../ui/Icon";
import type { AnalysisState, AnalysisStep, Card, ExtraKind, Library, LibraryKind, MediaHome, ScanState, StreamBrief } from "./types";

/** De sorteringen van GET /libraries/{id}/items (sort=). */
export type Sort = "title" | "added" | "year";
export const SORTS: readonly Sort[] = ["title", "added", "year"];

/** De soorten in een lijst (type=); een bibliotheek muziek kent ze niet (dat is M9). */
export type ListType = "movie" | "show" | "video";

/** Hooguit zo lang mag de naam van een bibliotheek zijn (LibraryIn.name). */
export const NAME_MAX = 200;

/** Welke soorten een bibliotheek in de lijst kan tonen; de eerste is wat de server zonder
 * type= geeft. Eén of geen: dan geen keuze op de pagina. */
export function typesFor(kind: LibraryKind): readonly ListType[] {
  switch (kind) {
    case "movies":
      return ["movie", "video"];
    case "shows":
      return ["show", "video"];
    case "videos":
      return ["video"];
    default:
      return [];
  }
}

/** ?sort= uit het adres; iets onbekends is de standaard (titel). */
export function parseSort(v: string | null | undefined): Sort {
  return SORTS.includes(v as Sort) ? (v as Sort) : "title";
}

/** ?type= uit het adres, als die bij deze bibliotheek hoort; anders undefined (de standaard van
 * de server, de eerste van typesFor). */
export function parseType(kind: LibraryKind, v: string | null | undefined): ListType | undefined {
  const types = typesFor(kind);
  return types.includes(v as ListType) && v !== types[0] ? (v as ListType) : undefined;
}

/** Het soort dat de lijst nu toont (voor de keuze op de pagina). */
export function shownType(kind: LibraryKind, type: ListType | undefined): ListType | undefined {
  return type ?? typesFor(kind)[0];
}

/** Bezig met scannen (in de rij of aan het lopen). */
export function scanBusy(s: ScanState): boolean {
  return s === "queued" || s === "running";
}

/** Het icoon van een soort bibliotheek. */
export function kindIcon(kind: LibraryKind): IconName {
  return kind === "music" ? "audio" : kind === "games" ? "grid" : kind === "books" ? "document" : "video";
}

/** De naam die de dialoog voorstelt: die van de map, ingekort. */
export function defaultName(folderName: string): string {
  return folderName.trim().slice(0, NAME_MAX);
}

/** De naam uit het veld van de dialoog: leeg betekent "de naam van de map" (de server kiest),
 * anders ingekort tot NAME_MAX. */
export function nameToSend(value: string): string | undefined {
  const name = value.trim();
  return name ? name.slice(0, NAME_MAX) : undefined;
}

interface EventLike {
  type: string;
  data: Record<string, unknown>;
}

/** Laat deze gebeurtenis de lijst van deze bibliotheek opnieuw laden? media.item en
 * media.library van deze bibliotheek, en een nieuwe verbinding (dan kan er iets gemist zijn). */
export function affectsLibrary(e: EventLike, libraryId: string): boolean {
  if (e.type === "connected") return true;
  if (e.type !== "media.item" && e.type !== "media.library") return false;
  return e.data.library_id === libraryId;
}

/** Laat deze gebeurtenis de start (/media) opnieuw laden? Alles van bibliotheken en items, de
 * stand van het kijken (Verder kijken), delingen (een bibliotheek die je nu wel of niet ziet). */
/** Films, Series en Video's (Jonas 8-12: Video weer opgesplitst): de start van media voor één
 * soort, op een eigen adres. */
export const HOME_KINDS = { "/media/films": "movies", "/media/series": "shows", "/media/videos": "videos" } as const;
export type HomeKind = (typeof HOME_KINDS)[keyof typeof HOME_KINDS];

export function homeKindAt(path: string): HomeKind | null {
  return (HOME_KINDS as Record<string, HomeKind>)[path.replace(/\/+$/, "")] ?? null;
}

/** De start (GET /media/home) met alleen de bibliotheken van deze soort en hun kaarten. */
export function homeFor(home: MediaHome, kind: HomeKind | null): MediaHome {
  if (kind === null) return home;
  const libraries = home.libraries.filter((l) => l.kind === kind);
  const ids = new Set(libraries.map((l) => l.id));
  const mine = (cards: Card[]) => cards.filter((c) => c.library_id !== null && ids.has(c.library_id));
  return {
    libraries,
    continue: mine(home.continue),
    next_up: mine(home.next_up),
    recent: mine(home.recent),
    released: mine(home.released ?? []),
    library_rows: (home.library_rows ?? []).filter((r) => ids.has(r.library_id)),
  };
}

export function affectsHome(e: EventLike): boolean {
  return (
    e.type === "connected" ||
    e.type === "media.item" ||
    e.type === "media.library" ||
    e.type === "playback.progress" ||
    e.type.startsWith("share.")
  );
}

/** Laat deze gebeurtenis de pagina van dit item opnieuw laden? */
export function affectsItem(e: EventLike, nodeId: string): boolean {
  if (e.type === "connected") return true;
  if (e.type === "media.item" || e.type === "playback.progress") return e.data.node_id === nodeId;
  return false;
}

/** De stappen van de analyse in een vaste volgorde. */
export const ANALYSIS_STEPS: readonly AnalysisStep[] = ["probe", "keyframes", "subs", "sprites", "audio_info"];

/** De stappen die er zijn, in de vaste volgorde. */
export function analysisRows(a: Partial<Record<AnalysisStep, AnalysisState>>): [AnalysisStep, AnalysisState][] {
  const out: [AnalysisStep, AnalysisState][] = [];
  for (const step of ANALYSIS_STEPS) {
    const state = a[step];
    if (state) out.push([step, state]);
  }
  return out;
}

/** Een spoor kort: "h264", "aac · nl · Commentaar". */
export function streamText(s: Pick<StreamBrief, "codec" | "lang" | "title">): string {
  return [s.codec, s.lang, s.title].filter((x): x is string => typeof x === "string" && x.length > 0).join(" · ");
}

/** Het soort dat de dialoog voorstelt, uit de naam van de map ("Series", "Muziek", "Video's");
 * anders films. Alleen een voorstel: de gebruiker kiest. */
export function guessKind(folderName: string): LibraryKind {
  const name = folderName.toLowerCase();
  if (/\b(series?|shows?|tv)\b/.test(name)) return "shows";
  if (/\b(muziek|music|audio)\b/.test(name)) return "music";
  if (/\b(video'?s?|clips?|home ?video'?s?)\b/.test(name)) return "videos";
  return "movies";
}

/** Waarom deze map in de kiezer van /media (Nieuwe bibliotheek) geen bibliotheek kan worden,
 * zoals de haak in Bestanden: niet van jou, of er staat al een bibliotheek op (met haar naam).
 * null: het mag. De rest (nesting, het maximum) zegt de server in de dialoog. */
export function pickProblem(
  folder: Pick<FileNode, "id" | "permission">,
  libraries: readonly Pick<Library, "root_id" | "name">[],
): { reason: "notOwner" } | { reason: "already"; name: string } | null {
  if (permissionOf(folder) !== "owner") return { reason: "notOwner" };
  const lib = libraries.find((l) => l.root_id === folder.id);
  return lib ? { reason: "already", name: lib.name } : null;
}

/** De sleutel van een soort extra in het woordenboek ("other" is daar "misc": een object met
 * de sleutel other is voor i18n een meervoudsvorm). */
export function extraKey(kind: ExtraKind): Exclude<ExtraKind, "other"> | "misc" {
  return kind === "other" ? "misc" : kind;
}
