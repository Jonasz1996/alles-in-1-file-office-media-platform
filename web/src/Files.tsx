// Een map (/ of /map/:id): van jezelf, of een map die met je gedeeld is. Ook met 10.000 items
// soepel: de inhoud komt in pagina's (browser/folderStore.ts), de lijst en het raster tonen alleen
// wat in beeld is (browser/FileList.tsx, FileGrid.tsx), en live wijzigingen werken de lijst bij
// zonder alles opnieuw te laden. Selecteren met muis, aanraking en toetsenbord; acties uit één
// register (browser/actions.ts) in de selectiebalk, het contextmenu en als sneltoets; slepen
// naar een map in de lijst of in het pad; bestanden van buiten de browser loslaten = uploaden.
// Waar je mag schrijven is "Nieuwe map" het menu Nieuw (O): Map plus wat office/newItems.ts geeft
// (Tekstbestand altijd, sinds 0.8.3; met office ook Document, Werkblad en Presentatie).

import {
  type DragEvent,
  type JSX,
  memo,
  type ReactNode,
  Suspense,
  useCallback,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { api, ApiError, type FileNode } from "./api";
import { makeSampleFolders, openTour } from "./onboarding/tour";
import {
  type ActionEnv,
  actionLabel,
  actionMenuItems,
  actionsVersion,
  availability,
  type BrowserAction,
  findAction,
  subscribeActions,
} from "./browser/actions";
import { actionShortcuts } from "./browser/actionKeys";
import { browserApi } from "./browser/api";
import { clipboard } from "./browser/clipboard";
import { dragState, hasNodes } from "./browser/dragState";
import { FileGrid } from "./browser/FileGrid";
import { FileList } from "./browser/FileList";
import { FilterBox } from "./browser/FilterBox";
import { filterIds } from "./browser/filter";
import { focusRow, rowElement } from "./browser/rowEvents";
import { nextSort, SERVER_SORT, type Sort, type SortKey, sortIds } from "./browser/sort";
import { canUndo, undoLast } from "./browser/undo";
import { useBrowserUi } from "./browser/useBrowserUi";
import { useDrag } from "./browser/useDrag";
import { loadView, saveView, useFolderStore, type View } from "./browser/useFolder";
import { isGuest, useCurrentUser } from "./currentUser";
import { loadFavorites } from "./favorites/store";
import { errorText, fmt, lazyWithAreas, t } from "./i18n";
import { Link } from "./links";
import { useOfficeStatus } from "./office";
import { newItems } from "./office/newItems";
import { openPdf } from "./browser/pdfOpen";
import { markReady } from "./perf";
import { navigate, type RouteProps, useNavSection, useRestoreScroll } from "./router";
import { SEARCH_INPUT_ID } from "./search/appBar";
import { ShareDialog } from "./ShareDialog";
import { canWrite, folderActions, isShared, permissionOf } from "./sharing";
import { Button, IconButton } from "./ui/Button";
import { prompt } from "./ui/dialogs";
import { useFocusBack } from "./ui/focusBack";
import { Icon } from "./ui/Icon";
import { useScope, useShortcuts, type Shortcut } from "./ui/keys";
import { Menu, MenuButton } from "./ui/Menu";
import type { MenuItem } from "./ui/menu";
import { SharedTabs } from "./shares/SharedTabs";
import { usePlugins } from "./plugins";
import { SECTION_LIST, type Section, useSections } from "./blobinfo/sections";
import { PageTitle } from "./ui/PageTitle";
import { quotaFull } from "./ui/quota";
import { checkSelect, clickSelect, keySelect, rowSelect, SelectionStore, useSelection } from "./ui/selection";
import { announce, toast } from "./ui/toast";
import { hasFiles, UploadButtons, uploadDropped } from "./upload/index";
import { useViewerParam, Viewer } from "./viewer";

/** Het voorbeeldpaneel (UX 1-12): een eigen chunk, pas als het aan staat. */
const Preview = lazyWithAreas(() => import("./browser/Preview"), ["browser"]);
const PREVIEW_KEY = "browser.preview";

function loadPreview(): boolean {
  try {
    return localStorage.getItem(PREVIEW_KEY) === "1";
  } catch {
    return false;
  }
}
import { withViewing } from "./viewer/param";
import "./files.css";
import "./share.css";
import "./browser/browser.css";

/** Acties die in de selectiebalk een eigen knop hebben (de rest staat in het menu ⋯). */
const BAR_ACTIONS = ["download", "share", "move", "copyTo", "trash"];
/** Niets geselecteerd: altijd dezelfde lege lijst (de selectiebalk volgt met useDeferredValue en
 * hoeft dan niet bij elke nieuwe pagina van de map opnieuw) */
const NO_NODES: FileNode[] = [];

export default function Files({ params }: RouteProps): JSX.Element {
  // De sneltoets-scope van de bestandsbrowser (P0): P3 (U, Shift+U) en P2 registreren hun
  // toetsen in "browser"; P2 houdt deze regel
  useScope("browser");
  const folderId = params.id ?? null;
  // Een andere map: alles opnieuw (selectie, filter, focus, store)
  return <FolderView key={folderId ?? ""} folderId={folderId} />;
}

interface OpenMenu {
  items: readonly MenuItem[];
  at: { x: number; y: number } | HTMLElement;
  label: string;
  restore: Element | null;
  /** Waar de focus in het menu begint (standaard het eerste item) */
  focus?: "first" | "last";
  /** Het menu Nieuw van de werkbalk (voor aria-expanded op zijn knop) */
  newMenu?: boolean;
}

function useActionsVersion(): number {
  return useSyncExternalStore(subscribeActions, actionsVersion, actionsVersion);
}

/**
 * Een bibliotheek als sectie van Mijn bestanden (Jonas 8-12, blobinfo/LibrarySections.tsx): de
 * gewone lijst van haar hoofdmap, zonder kop, pad of werkbalk. Weergave, sortering en filter zijn
 * die van de pagina.
 */
interface SectionMode {
  view: View;
  sort: Sort;
  onSort(key: SortKey): void;
  /** Het filter van de pagina (bijgesneden) */
  words: string;
}

/** Selecteren gebeurt in één lijst tegelijk: wie iets selecteert, maakt de andere leeg. */
let selecting: { clear(): void } | null = null;

/** Staat de focus in de lijst van een bibliotheek (een sectie)? Dan zijn de sneltoetsen van die
 * lijst, niet die van Bestanden. */
function focusInSection(): boolean {
  const el = document.activeElement;
  return el instanceof Element && el.closest(`[${SECTION_LIST}]`) !== null;
}

function FolderView({ folderId, section }: { folderId: string | null; section?: SectionMode }): JSX.Element {
  const user = useCurrentUser();
  const me = user?.id ?? null;
  const guest = isGuest(user);
  const plugins = usePlugins();
  const { store, snap } = useFolderStore(folderId);
  const folder = snap.folder;
  const shared = isShared(folder);
  const can = folderActions(folder);
  // Een map van iemand anders hoort bij "Gedeeld met mij" (gasten hebben alleen dat)
  useNavSection(!section && (guest || shared) ? "shared" : null);
  // Favorieten (BACKLOG punt 25): de lijst voor het menu, één keer per sessie
  useEffect(() => {
    if (me && !guest && !section) loadFavorites(me).catch(() => undefined);
  }, [me, guest]);
  useActionsVersion();

  // Mijn bestanden met de plugin blobinfo: elke bibliotheek een eigen sectie, en deze lijst
  // (Bestanden) zonder hun hoofdmappen. Eerst even wachten op de secties (hooguit 1,5 s): anders
  // springt de lijst.
  const atRoot = folderId === null && !guest && !section;
  const sections = useSections(me, atRoot, plugins === null ? null : plugins.has("blobinfo"));
  const lib =
    sections.data && sections.mod && sections.data.sections.length > 0
      ? { data: sections.data, view: sections.mod.default }
      : null;
  const libraryRoots = useMemo(
    () => (lib ? new Set(lib.data.sections.map((s) => s.root_id)) : null),
    [lib?.data.sections],
  );
  const mainClosed = !!lib && lib.data.layout.closed.includes("outside");

  const [ownView, setViewState] = useState<View>(loadView);
  const [ownSort, setSort] = useState<Sort>(SERVER_SORT);
  const [filter, setFilter] = useState("");
  const view = section ? section.view : ownView;
  const sort = section ? section.sort : ownSort;
  const [selection] = useState(() => new SelectionStore());
  const sel = useSelection(selection);
  const clip = useSyncExternalStore(clipboard.subscribe, clipboard.getSnapshot, clipboard.getSnapshot);
  const [viewing, setViewing] = useViewerParam();
  // Een nieuw tekstbestand: de viewer begint met bewerken (één keer: weg zodra hij iets anders toont)
  const [editText, setEditText] = useState<string | null>(null);
  useEffect(() => {
    if (editText !== null && viewing !== editText) setEditText(null);
  }, [viewing]);
  const [sharingFolder, setSharingFolder] = useState(false);
  const [dropId, setDropId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [menu, setMenu] = useState<OpenMenu | null>(null);
  const [focus, setFocus] = useState<{ index: number; id: string | null }>({ index: -1, id: null });
  const listRef = useRef<HTMLDivElement>(null);
  const scrollTo = useRef<((i: number) => void) | null>(null);
  const newButton = useRef<HTMLButtonElement>(null);
  const office = useOfficeStatus();

  const setView = useCallback((v: View) => {
    setViewState(v);
    saveView(v);
  }, []);

  // --- wat er getoond wordt: de volgorde en het filter ---
  const words = section ? section.words : filter.trim();
  // Zodra de hele map er is, altijd zelf sorteren, ook op naam: zoals een mens leest, zonder
  // hoofdletters ("mfa codes" vóór "Nieuwe map") en met getallen ("foto 2" vóór "foto 10"). Tot
  // dan de volgorde van de server (een al gesorteerde lijst kost TimSort bijna niets).
  const custom = snap.complete;
  const reorder = custom || words !== "" || libraryRoots !== null;
  const viewIds = useMemo(() => {
    let ids = snap.ids;
    if (libraryRoots) ids = ids.filter((id) => !libraryRoots.has(id));
    if (custom) ids = sortIds(ids, snap.nodes, sort);
    if (words) ids = filterIds(ids, snap.nodes, words);
    return ids;
    // version: de nodes zelf veranderden (de Map wordt in place bijgewerkt)
  }, [snap.ids, reorder ? snap.version : 0, custom, sort, words, libraryRoots]);
  // Zonder filter of eigen sortering staan wat nog niet geladen is er al (lege rijen)
  const count = reorder ? viewIds.length : Math.max(snap.total, viewIds.length);
  // Hoeveel hoofdmappen van bibliotheken eruit gingen (voor "x van y" in het filter)
  const hiddenRoots = useMemo(
    () => (libraryRoots ? snap.ids.reduce((n, id) => n + (libraryRoots.has(id) ? 1 : 0), 0) : 0),
    [snap.ids, libraryRoots],
  );
  const indexOf = useMemo(() => {
    const m = new Map<string, number>();
    viewIds.forEach((id, i) => m.set(id, i));
    return m;
  }, [viewIds]);
  const get = useCallback(
    (i: number): FileNode | undefined => {
      const id = viewIds[i];
      return id === undefined ? undefined : snap.nodes.get(id);
    },
    [viewIds, snap.version],
  );

  const focusIndex =
    focus.id !== null && indexOf.has(focus.id) ? (indexOf.get(focus.id) as number) : Math.min(focus.index, count - 1);
  const focused = focusIndex >= 0 ? get(focusIndex) : undefined;

  // Wat er niet meer is (weggegooid, verplaatst), is ook niet meer geselecteerd
  useEffect(() => {
    const s = selection.getSnapshot();
    if (s.selected.size === 0 && s.anchor === null && s.focus === null) return;
    selection.retain(new Set(snap.ids));
  }, [snap.ids, selection]);
  // Met secties: selecteren in de ene lijst maakt de andere leeg (één selectie, één selectiebalk)
  const [claim] = useState(() => ({ clear: () => selection.clear() }));
  useEffect(() => {
    if (sel.selected.size === 0 || selecting === claim) return;
    const other = selecting;
    selecting = claim;
    other?.clear();
  }, [sel.selected, claim]);
  useEffect(
    () => () => {
      if (selecting === claim) selecting = null;
    },
    [claim],
  );
  // Bestanden dichtgeklapt: wat daar geselecteerd was, is niet meer te zien (en Delete mag er
  // dan niets mee doen)
  useEffect(() => {
    if (mainClosed) selection.clear();
  }, [mainClosed, selection]);

  const selected = useMemo(() => {
    const out: FileNode[] = [];
    for (const id of sel.selected) {
      const n = snap.nodes.get(id);
      if (n) out.push(n);
    }
    return out.length ? out : NO_NODES;
  }, [sel.selected, snap.version]);
  /** Waar een sneltoets op werkt: de selectie, of anders de rij met de focus. */
  const target = selected.length ? selected : focused ? [focused] : [];
  // Het voorbeeldpaneel: aan of uit, onthouden in deze browser
  const [preview, setPreviewOn] = useState(loadPreview);
  function setPreview(on: boolean): void {
    setPreviewOn(on);
    try {
      localStorage.setItem(PREVIEW_KEY, on ? "1" : "0");
    } catch {
      // privévenster: alleen voor nu
    }
  }

  const env: ActionEnv = { folder, clip, me, guest };
  const { ui, dialogs, transfer } = useBrowserUi({
    folder,
    me,
    // Een PDF: meteen in een editor (bug 13); anders de viewer
    openFile: (n) => openPdf(n, guest) || setViewing(n.id),
    onUpsert: (nodes) => store.upsert(nodes),
    onRemove: (ids) => store.remove(ids),
    onRefresh: (ids) => store.refresh(ids),
  });

  function runAction(action: BrowserAction, nodes: readonly FileNode[]): void {
    const a = availability(action, nodes, env);
    if (!a.visible) return;
    if (!a.enabled) {
      if (a.reason) toast(a.reason);
      return;
    }
    void action.run(nodes, { ...env, ui });
  }

  /** restore: waar de focus na Escape heen gaat (anders wat hem nu heeft). */
  function openMenu(nodes: readonly FileNode[], at: OpenMenu["at"], restore?: Element | null): void {
    const items = actionMenuItems(nodes, env, (action) => runAction(action, nodes));
    if (!items.length) return;
    const label = nodes.length === 1 ? t("browser.row.actions", { name: nodes[0].name }) : t("browser.selection.menu");
    setMenu({ items, at, label, restore: restore ?? document.activeElement });
  }

  // --- selecteren en de focus ---
  function selectOnly(node: FileNode): void {
    selection.set(clickSelect(selection.getSnapshot(), viewIds, node.id, { shift: false, toggle: false }));
  }

  const rowCallbacks = {
    count,
    focusIndex,
    onSelect(i: number, mods: { shift: boolean; toggle: boolean }) {
      const node = get(i);
      if (!node) return;
      setFocus({ index: i, id: node.id });
      selection.set(rowSelect(selection.getSnapshot(), viewIds, node.id, mods));
    },
    onToggle(i: number, shift: boolean) {
      const node = get(i);
      if (!node) return;
      setFocus({ index: i, id: node.id });
      selection.set(checkSelect(selection.getSnapshot(), viewIds, node.id, shift));
    },
    onOpen(i: number) {
      const node = get(i);
      if (node) ui.open(node);
    },
    onMenu(i: number, at: OpenMenu["at"]) {
      const node = get(i);
      if (!node) return;
      setFocus({ index: i, id: node.id });
      const s = selection.getSnapshot();
      if (!s.selected.has(node.id)) {
        selectOnly(node);
        openMenu([node], at);
      } else openMenu(selected.length ? selected : [node], at);
    },
    onMove(i: number, mods: { shift: boolean; toggle: boolean }) {
      const node = get(i);
      const from = get(focusIndex)?.id;
      setFocus({ index: i, id: node?.id ?? null });
      if (node) selection.set(keySelect(selection.getSnapshot(), viewIds, node.id, mods, from));
    },
    onFocusRow(i: number) {
      setFocus({ index: i, id: get(i)?.id ?? null });
    },
  };

  // --- slepen ---
  const drag = useDrag({
    get,
    pick: (i) => {
      const node = get(i);
      if (!node) return [];
      // Een rij buiten de selectie sleept alleen zichzelf, en de selectie blijft zoals hij is:
      // een selectiebalk die tijdens het slepen verschijnt, schuift de lijst onder de muis weg
      // (en tijdens dragstart laat Chromium de sleep dan zelfs meteen afbreken)
      if (!selection.has(node.id)) return [node];
      return selected;
    },
    folderId: folder?.id ?? folderId,
    me,
    setDropId,
    transfer: (nodes, to, mode) => void transfer(nodes, to, mode),
    // Van je pc op een map in de lijst of in het pad: in die map (synchroon, vóór elke await)
    upload: {
      can: (target) => canWrite(permissionOf(target)),
      drop: (dt, target) => {
        setDragging(false);
        uploadDropped(dt, target.id);
        announce(t("browser.uploadInto", { name: target.name }));
      },
    },
    lookup: (ids) => browserApi.lookup(ids),
  });

  /** Boven de lijst van een bibliotheek (een sectie): die doet het zelf, in haar eigen map. */
  const overSection = (e: DragEvent<HTMLElement>) =>
    !section && e.target instanceof Element && e.target.closest(`[${SECTION_LIST}]`) !== null;

  function onPageDragOver(e: DragEvent<HTMLElement>) {
    if (!section) drag.edge(e); // de pagina scrolt, ook boven een sectie
    if (overSection(e)) {
      setDragging(false);
      return;
    }
    // Uit een ander venster van het platform, op de lege ruimte: in de map die open staat
    if (folder && !dragState.get() && hasNodes(e.dataTransfer)) {
      drag.target(folder).onDragOver(e);
      return;
    }
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault(); // anders opent de browser het bestand
    e.dataTransfer.dropEffect = can.upload ? "copy" : "none";
    setDragging(can.upload);
  }

  function onPageDrop(e: DragEvent<HTMLElement>) {
    setDragging(false);
    if (overSection(e)) return;
    if (folder && !dragState.get() && hasNodes(e.dataTransfer)) {
      drag.target(folder).onDrop(e);
      return;
    }
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault();
    // Synchroon, vóór elke await: daarna is dataTransfer leeg
    if (can.upload && folder) uploadDropped(e.dataTransfer, folder.id);
    else if (folder) toast(t("browser.readOnly"), { kind: "error" });
  }

  // --- nieuwe map ---
  async function newFolder(): Promise<void> {
    if (!folder || !can.mkdir) return;
    const name = (
      await prompt({
        title: t("browser.newFolder.title"),
        label: t("browser.newFolder.label"),
        confirm: t("browser.newFolder.confirm"),
        validate: (v) => (v.trim() ? null : t("common.dialog.required")),
      })
    )?.trim();
    if (!name) return;
    try {
      const made = await api.mkdir(folder.id, name);
      store.upsert([made]);
      announce(t("browser.newFolder.created", { name: made.name }));
      setFocus({ index: -1, id: made.id });
      selection.set(clickSelect(selection.getSnapshot(), [made.id], made.id, { shift: false, toggle: false }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  // --- een nieuwe gebruiker (UX 1-12, idee 6): een lege eigen hoofdmap toont een welkom met de
  // rondleiding en voorbeeldmappen (geen venster dat vanzelf opengaat: dat zou een eerste upload
  // in de weg zitten) ---
  const welcome = folderId === null && !guest && can.mkdir && snap.status === "ready" && snap.total === 0;
  const [samples, setSamples] = useState(false);
  async function addSamples(): Promise<void> {
    if (!folder) return;
    setSamples(true);
    try {
      const parent = folder.id;
      const made = await makeSampleFolders(
        (name) => api.mkdir(parent, name),
        (e) => e instanceof ApiError && e.code === "name_taken",
      );
      store.upsert(made);
      announce(t("browser.welcome.made", { n: made.length }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setSamples(false);
    }
  }

  // --- het menu Nieuw (fase 4): Map plus de items van office/newItems.ts (Tekstbestand altijd, de
  // kantoorsoorten met office); zonder items de knop van fase 3 ---
  const extraNew: MenuItem[] =
    folder && can.mkdir
      ? newItems({
          folder,
          status: office,
          added: (node) => store.upsert([node]),
          openText: (node) => {
            setEditText(node.id);
            setViewing(node.id);
          },
        })
      : [];
  const newMenu = extraNew.length > 0;
  const newMenuItems = (): MenuItem[] => [
    {
      id: "new-folder",
      label: t("browser.office.new.folder"),
      icon: "new-folder",
      shortcut: "n",
      onSelect: () => void newFolder(),
    },
    ...extraNew,
  ];
  const newMenuOpen = menu?.newMenu === true;
  function openNewMenu(focus: "first" | "last"): void {
    const el = newButton.current;
    if (!el) return;
    setMenu({ items: newMenuItems(), at: el, label: t("browser.office.newMenu"), restore: el, focus, newMenu: true });
  }

  // De rij met de focus gaat weg (naar de prullenbak, verplaatst, ook door iemand anders): de
  // focus valt dan naar <body>, waar de pijltjes en sneltoetsen van de lijst niet meer werken.
  // Stond de focus het laatst in de lijst, dan gaat hij naar de rij die nu op die plek staat.
  const listHadFocus = useRef(false);
  useEffect(() => {
    const onFocusIn = (e: FocusEvent) => {
      listHadFocus.current = !!listRef.current?.contains(e.target as Node);
    };
    document.addEventListener("focusin", onFocusIn);
    return () => document.removeEventListener("focusin", onFocusIn);
  }, []);
  useLayoutEffect(() => {
    const active = document.activeElement;
    if (!listHadFocus.current || count === 0 || (active && active !== document.body)) return;
    focusRow(listRef, Math.max(0, Math.min(focusIndex, count - 1)));
  }, [indexOf]);

  // Een nieuwe map (of ander doel van de focus) in beeld en met de focus, zodra hij in de lijst staat
  const wantFocus = useRef<string | null>(null);
  useEffect(() => {
    if (focus.index === -1 && focus.id !== null) wantFocus.current = focus.id;
  }, [focus]);
  useEffect(() => {
    const id = wantFocus.current;
    if (id === null || !indexOf.has(id)) return;
    wantFocus.current = null;
    const i = indexOf.get(id) as number;
    setFocus({ index: i, id });
    scrollTo.current?.(i);
    focusRow(listRef, i);
  }, [indexOf]);

  // --- sorteren ---
  const sortBlocked = snap.complete ? null : t("browser.sort.waiting");
  function changeSort(key: SortKey) {
    if (sortBlocked) return;
    if (section) section.onSort(key);
    else setSort((s) => nextSort(s, key));
  }

  // --- sneltoetsen (scope browser) ---
  // Die van deze lijst (acties, selecteren, het menu, een nieuwe map) en die van de pagina. Een
  // bibliotheek als sectie heeft alleen de eerste, en alleen met de focus in haar lijst; Bestanden
  // dan niet als de focus in zo'n sectie staat (anders gooit Delete daar iets van hier weg).
  const inList = () => !!listRef.current?.contains(document.activeElement);
  const listKeys: Shortcut[] = actionShortcuts(target, env, runAction, inList);
  listKeys.push(
    {
      combo: " ",
      label: t("browser.keys.toggle"),
      when: () => inList() && !!focused,
      run: () => focused && selection.toggle(focused.id),
    },
    {
      combo: "mod+a",
      label: t("browser.keys.selectAll"),
      when: () => viewIds.length > 0,
      run: () => {
        selection.selectAll(viewIds);
        announce(t("browser.selected", { n: viewIds.length }));
      },
    },
    {
      combo: "escape",
      label: t("browser.keys.clear"),
      when: () => sel.selected.size > 0,
      run: () => selection.clear(),
    },
    {
      combo: ["shift+f10", "contextmenu"],
      label: t("browser.keys.menu"),
      when: () => target.length > 0,
      run: () => {
        // De rij met de focus, ook als die er pas in het volgende frame echt op staat (End en
        // meteen Shift+F10): Escape zet hem daar terug
        const el = rowElement(listRef.current, focusIndex);
        openMenu(target, el ?? listRef.current ?? document.body, el);
      },
    },
    {
      combo: "n",
      label: t("browser.keys.newFolder"),
      when: () => can.mkdir,
      run: () => void newFolder(),
    },
    {
      combo: "o",
      label: t("browser.office.keys.newMenu"),
      when: () => newMenu && newButton.current !== null,
      run: () => openNewMenu("first"),
    },
  );
  const pageKeys: Shortcut[] = [
    {
      combo: "mod+z",
      label: t("browser.undo"),
      when: canUndo,
      run: undoLast,
    },
    {
      combo: "g",
      label: t("browser.keys.view"),
      run: () => setView(view === "list" ? "grid" : "list"),
    },
    // Ctrl/Cmd+F is sinds 1-12 het zoekveld bovenaan (zoeken in deze map, search/appBar.ts)
    {
      combo: "p",
      label: t("browser.keys.preview"),
      run: () => setPreview(!preview),
    },
    {
      combo: "/",
      label: t("browser.keys.search"),
      run: () => focusInput(SEARCH_INPUT_ID),
    },
  ];
  const gate =
    (ok: () => boolean) =>
    (b: Shortcut): Shortcut => ({ ...b, when: () => ok() && (b.when ? b.when() : true) });
  const shortcuts = section
    ? listKeys.map(gate(inList))
    : [...listKeys.map(gate(() => !focusInSection())), ...pageKeys];
  useShortcuts(shortcuts, { scope: "browser" });

  // --- klaar en scrollpositie ---
  const ready = snap.status === "ready" && sections.settled;
  useEffect(() => {
    if (!ready || section) return;
    // Na de eerste rijen op het scherm (de meting van de eerste weergave)
    const frame = requestAnimationFrame(() => markReady("folder"));
    return () => cancelAnimationFrame(frame);
  }, [ready]);
  useRestoreScroll(ready && !section);

  // --- de viewer: de bestanden in de volgorde van de lijst ---
  const open = viewing !== null;
  const viewerItems = useMemo(() => {
    if (!open) return [];
    const out: FileNode[] = [];
    // Ook het bestand dat open moet als het filter het verbergt (een nieuw tekstbestand)
    for (const id of withViewing(viewIds, snap.ids, viewing)) {
      const n = snap.nodes.get(id);
      if (n && n.kind === "file") out.push(n);
    }
    return out;
  }, [open, viewIds, snap.ids, viewing, snap.version]);
  const viewIndex = viewing ? viewerItems.findIndex((n) => n.id === viewing) : -1;

  const cut = useMemo(() => new Set(clip?.mode === "cut" ? clip.nodes.map((n) => n.id) : []), [clip]);
  const isCut = useCallback((id: string) => cut.has(id), [cut]);

  // --- de kop: pad, titel en wat je hier mag ---
  const title = folder ? (folder.parent_id === null && !shared ? t("browser.title") : folder.name) : t("browser.title");
  const crumbs = useMemo(() => crumbList(snap.path), [snap.path]);

  const folderItems = (): MenuItem[] => {
    const items: MenuItem[] = [];
    // Met office het menu Nieuw als submenu (dezelfde items als in de werkbalk)
    if (newMenu)
      items.push({ id: "new", label: t("browser.office.newMenu"), icon: "new-folder", items: newMenuItems() });
    else if (can.mkdir)
      items.push({
        id: "new-folder",
        label: t("browser.newFolder.button"),
        icon: "new-folder",
        shortcut: "n",
        onSelect: () => void newFolder(),
      });
    const paste = findAction("paste");
    if (paste) {
      const a = availability(paste, [], env);
      if (a.visible)
        items.push({
          id: "paste",
          label: actionLabel(paste, []),
          shortcut: "mod+v",
          disabled: !a.enabled,
          reason: a.reason,
          onSelect: () => runAction(paste, []),
        });
    }
    items.push({
      id: "select-all",
      label: t("browser.selection.all"),
      shortcut: "mod+a",
      disabled: viewIds.length === 0,
      onSelect: () => selection.selectAll(viewIds),
    });
    if (folder && !guest)
      items.push({
        id: "download-folder",
        label: t("browser.folder.download"),
        icon: "download",
        separatorBefore: true,
        onSelect: () => ui.download([folder]),
      });
    if (can.share)
      items.push({
        id: "share-folder",
        label: t("browser.folder.share"),
        icon: "share",
        onSelect: () => setSharingFolder(true),
      });
    return items;
  };

  const sortItems = (): MenuItem[] => {
    const keys: SortKey[] = ["name", "size", "modified"];
    const out: MenuItem[] = [];
    for (const key of keys) {
      for (const dir of ["asc", "desc"] as const) {
        out.push({
          id: `${key}-${dir}`,
          label: t(`browser.sort.${dir}`, { key: t(`browser.sort.${key}`) }),
          checked: sort.key === key && sort.dir === dir,
          radio: true,
          disabled: !!sortBlocked && !(key === "name" && dir === "asc"),
          reason: sortBlocked ?? undefined,
          onSelect: () => setSort({ key, dir }),
        });
      }
    }
    return out;
  };

  const folderMenu = <MenuButton icon="more" label={t("browser.selection.folderMenu")} items={folderItems} />;

  // De selectiebalk met lage voorrang (useDeferredValue): een toets in de lijst (PageDown
  // verplaatst ook de selectie) zet eerst de focus en de rijen, de balk volgt een frame later.
  // De knoppen werken op wat nu geselecteerd is (latest), net als de sneltoetsen.
  const barNodes = useDeferredValue(selected);
  const barEnv = useMemo((): ActionEnv => ({ folder, clip, me, guest }), [folder, clip, me, guest]);
  const latest = useRef({ selected, runAction, openMenu, focusIndex: focus.index, count });
  latest.current = { selected, runAction, openMenu, focusIndex: focus.index, count };
  const barActions = useMemo(
    () => ({
      onRun: (action: BrowserAction) => latest.current.runAction(action, latest.current.selected),
      onMenu: (el: HTMLElement) => latest.current.openMenu(latest.current.selected, el),
      onClear: () => selection.clear(),
      onGone: () => {
        const { focusIndex: i, count: n } = latest.current;
        focusRow(listRef, Math.max(0, Math.min(i, n - 1)));
      },
    }),
    [selection],
  );

  const listProps = {
    ...rowCallbacks,
    get,
    version: snap.version,
    selected: sel.selected,
    isCut,
    dropId,
    ariaLabel: t("browser.list", { name: title }),
    scrollRef: scrollTo,
    drag: drag.rows,
  };

  // De lijst (of het raster) van deze map
  const listBlock =
    ready && count > 0 ? (
      <div ref={listRef} className="browser-items">
        {view === "list" ? (
          <FileList
            {...listProps}
            sort={custom ? sort : SERVER_SORT}
            sortBlocked={sortBlocked}
            onSort={changeSort}
            headerMenu={folderMenu}
          />
        ) : (
          <FileGrid {...listProps} />
        )}
      </div>
    ) : null;
  // Onder de lijst (browser.css: onderaan in beeld zolang hij laadt), niet erboven: een regel die
  // verdwijnt als alles er is, verschuift de rijen dan niet
  const progress = ready && !snap.complete && (
    <p className="muted browser-progress" aria-live="polite">
      {t("browser.loadingMore", { loaded: snap.ids.length, total: snap.total })}
    </p>
  );
  const loading = snap.status === "loading" || (snap.status === "ready" && !ready);
  const overlays = (
    <>
      {menu && (
        <Menu
          items={menu.items}
          anchor={menu.at}
          label={menu.label}
          initialFocus={menu.focus}
          onClose={(reason) => {
            const restore = menu.restore;
            setMenu(null);
            if (reason !== "outside" && restore instanceof HTMLElement && restore.isConnected) restore.focus();
          }}
        />
      )}

      {dialogs}
      {sharingFolder && folder && (
        <ShareDialog
          node={folder}
          onClose={() => setSharingFolder(false)}
          onChanged={() => store.refresh([folder.id])}
        />
      )}

      {viewIndex >= 0 && (
        <Suspense fallback={null}>
          <Viewer
            items={viewerItems}
            index={viewIndex}
            onIndexChange={(i) => setViewing(viewerItems[i].id)}
            onClose={() => setViewing(null)}
            editText={editText}
          />
        </Suspense>
      )}
    </>
  );
  const onDragLeave = (e: DragEvent<HTMLElement>) => {
    if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget)) setDragging(false);
  };

  // Een bibliotheek als sectie van Mijn bestanden: alleen haar lijst (data-section-list: zie
  // SECTION_LIST in blobinfo/sections.ts)
  if (section) {
    return (
      <div
        className={`browser-section${dragging ? " dropping" : ""}`}
        data-section-list=""
        onDragOver={onPageDragOver}
        onDragLeave={onDragLeave}
        onDrop={onPageDrop}
      >
        {barNodes.length > 0 && <SelectionBar nodes={barNodes} env={barEnv} {...barActions} />}
        {loading && <p className="muted">{t("browser.loading")}</p>}
        {snap.status === "gone" && <p className="muted">{t("browser.gone")}</p>}
        {snap.status === "error" && (
          <div className="browser-error">
            <p role="alert">{t("browser.loadError", { error: errorText(snap.error) })}</p>
            <Button onClick={() => store.start()}>{t("browser.retry")}</Button>
          </div>
        )}
        {ready && count === 0 && <p className="muted">{words ? t("browser.filter.none") : t("browser.empty")}</p>}
        {listBlock}
        {progress}
        {overlays}
      </div>
    );
  }

  const Sections = lib?.view;
  const sectionMode: SectionMode = {
    view,
    sort,
    onSort: (key) => setSort((s) => nextSort(s, key)),
    words,
  };

  return (
    <main
      className={`wide browser${dragging ? " dropping" : ""}`}
      onDragOver={onPageDragOver}
      onDragLeave={onDragLeave}
      onDrop={onPageDrop}
    >
      <nav className="crumbs" aria-label={t("browser.path")}>
        {crumbs.map((c, i) => {
          const node = c.node;
          const targetProps = node && node.id !== folder?.id ? drag.target(node) : null;
          return (
            <span key={c.href}>
              {i > 0 && <span aria-hidden="true"> / </span>}
              <Link
                to={c.href}
                className={node && node.id === dropId ? "drop-target" : undefined}
                aria-current={i === crumbs.length - 1 ? "page" : undefined}
                {...targetProps}
              >
                {c.label}
              </Link>
            </span>
          );
        })}
      </nav>
      <PageTitle
        actions={
          folderId === null ? (
            <>
              <Link to="/recent" className="btn">
                {t("browser.recent")}
              </Link>
              <Link to="/favorieten" className="btn">
                {t("browser.favorites")}
              </Link>
              <Link to="/activiteit" className="btn">
                {t("browser.activity")}
              </Link>
              {/* Dubbele bestanden: hier in plaats van in het hoofdmenu (Jonas, 1-12) */}
              {!guest && (
                <>
                  <Link to="/dubbel" className="btn">
                    {t("browser.dupes")}
                  </Link>
                  <Link to="/prullenbak" className="btn">
                    {t("browser.trashPage")}
                  </Link>
                </>
              )}
            </>
          ) : (
            folder && (
              <Link to={`/activiteit?map=${folder.id}`} className="btn">
                {t("browser.activity")}
              </Link>
            )
          )
        }
      >
        {title}
      </PageTitle>
      {folderId === null && !guest && <SharedTabs current="mine" />}
      {/* BACKLOG punt 9: vanaf 90 % van je limiet een waarschuwing, zodat een upload niet pas
          bij 100 % mislukt (alleen als de beheerder een limiet zette) */}
      {user && quotaFull(user.used_bytes, user.quota_bytes) && (
        <p className="folder-note quota-note" role="status" data-quota="">
          {t("browser.quota.nearlyFull", {
            used: fmt.bytes(user.used_bytes),
            total: fmt.bytes(user.quota_bytes),
          })}{" "}
          <Link to="/account">{t("browser.quota.account")}</Link>
        </p>
      )}
      {folder && shared && (
        <p className="muted folder-note">
          {folder.owner && <>{t("browser.sharedBy", { name: folder.owner.display_name })} · </>}
          {canWrite(permissionOf(folder)) ? t("browser.canEdit") : t("browser.readOnly")}
        </p>
      )}

      {snap.status === "gone" && (
        <div className="browser-gone">
          <p role="alert">{shared ? t("browser.goneShared") : t("browser.gone")}</p>
          <p>
            <Link to="/gedeeld">{t("browser.toShared")}</Link>
            {!guest && (
              <>
                {" · "}
                <Link to="/">{t("browser.toMine")}</Link>
              </>
            )}
          </p>
        </div>
      )}
      {snap.status === "error" && (
        <div className="browser-error">
          <p role="alert">{t("browser.loadError", { error: errorText(snap.error) })}</p>
          <Button onClick={() => store.start()}>{t("browser.retry")}</Button>
        </div>
      )}

      {snap.status !== "gone" && (
        <div className="browser-toolbar" role="toolbar" aria-label={t("browser.toolbar")}>
          {folder && <UploadButtons folderId={folder.id} canUpload={can.upload} />}
          {can.mkdir && !newMenu && (
            <Button icon="new-folder" onClick={() => void newFolder()}>
              {t("browser.newFolder.button")}
            </Button>
          )}
          {can.mkdir && newMenu && (
            <Button
              ref={newButton}
              icon="new-folder"
              aria-haspopup="menu"
              aria-expanded={newMenuOpen}
              aria-keyshortcuts="O"
              onClick={() => (newMenuOpen ? setMenu(null) : openNewMenu("first"))}
              onKeyDown={(e) => {
                if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
                e.preventDefault();
                openNewMenu(e.key === "ArrowDown" ? "first" : "last");
              }}
            >
              {t("browser.office.newMenu")}
            </Button>
          )}
          <span className="view-switch" role="group" aria-label={t("browser.view.label")}>
            <IconButton
              icon="list"
              label={t("browser.view.list")}
              pressed={view === "list"}
              onClick={() => setView("list")}
            />
            <IconButton
              icon="grid"
              label={t("browser.view.grid")}
              pressed={view === "grid"}
              onClick={() => setView("grid")}
            />
          </span>
          <IconButton
            icon="info"
            className="browser-preview-toggle"
            label={t("browser.preview.toggle")}
            pressed={preview}
            aria-keyshortcuts="P"
            onClick={() => setPreview(!preview)}
          />
          <MenuButton icon="sort-asc" label={t("browser.sort.label")} items={sortItems} />
          {view === "grid" && folderMenu}
          <FilterBox
            value={filter}
            onChange={setFilter}
            shown={viewIds.length}
            total={snap.ids.length - hiddenRoots}
            partial={!snap.complete}
          />
        </div>
      )}

      {barNodes.length > 0 && <SelectionBar nodes={barNodes} env={barEnv} {...barActions} />}

      {loading && <p className="muted">{t("browser.loading")}</p>}
      {ready && snap.total === 0 && snap.ids.length === 0 && (
        <div className="browser-empty">
          <p className="muted">{t("browser.empty")}</p>
          {welcome && (
            <div className="browser-welcome">
              <p>{t("browser.welcome.text")}</p>
              <p className="browser-welcome-actions">
                <Button onClick={openTour}>{t("browser.welcome.tour")}</Button>
                <Button busy={samples} onClick={() => void addSamples()}>
                  {t("browser.welcome.samples")}
                </Button>
              </p>
            </div>
          )}
          {can.upload && <p className="muted">{t("browser.emptyHint")}</p>}
        </div>
      )}
      {!Sections && ready && words !== "" && viewIds.length === 0 && snap.ids.length > 0 && (
        <p className="muted">{t("browser.filter.none")}</p>
      )}

      <div className={preview ? "browser-body with-preview" : "browser-body"}>
        {Sections && lib && ready ? (
          <Sections
            data={lib.data}
            main={
              listBlock ? (
                <>
                  {listBlock}
                  {progress}
                </>
              ) : words ? (
                <p className="muted">{t("browser.filter.none")}</p>
              ) : null
            }
            library={(s: Section): ReactNode => (
              <FolderView key={s.root_id} folderId={s.root_id} section={sectionMode} />
            )}
            onLayout={sections.setLayout}
          />
        ) : (
          listBlock
        )}
        {preview && ready && (
          <Preview
            nodes={target}
            onOpen={(n) => (n.kind === "dir" ? navigate(`/map/${n.id}`) : setViewing(n.id))}
            onClose={() => setPreview(false)}
          />
        )}
      </div>
      {!Sections && progress}
      {overlays}
    </main>
  );
}

/** De balk met de acties voor wat geselecteerd is (een memo: alleen opnieuw als de selectie of de
 * omgeving verandert). */
const SelectionBar = memo(function SelectionBar({
  nodes,
  env,
  onRun,
  onMenu,
  onClear,
  onGone,
}: {
  nodes: readonly FileNode[];
  env: ActionEnv;
  onRun(action: BrowserAction): void;
  onMenu(el: HTMLElement): void;
  onClear(): void;
  /** De balk verdwijnt (niets meer geselecteerd) terwijl de focus erin stond */
  onGone(): void;
}): JSX.Element {
  const more = useRef<HTMLButtonElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  useFocusBack(bar, onGone);
  const buttons: JSX.Element[] = [];
  for (const id of BAR_ACTIONS) {
    const action = findAction(id);
    if (!action) continue;
    const a = availability(action, nodes, env);
    if (!a.visible) continue;
    buttons.push(
      <Button
        key={id}
        icon={action.icon}
        variant={action.danger ? "danger" : "default"}
        aria-disabled={a.enabled ? undefined : true}
        title={a.reason}
        onClick={() => onRun(action)}
      >
        {actionLabel(action, nodes)}
      </Button>,
    );
  }
  return (
    <div ref={bar} className="selection-bar" role="toolbar" aria-label={t("browser.selection.label")}>
      <span className="selection-count" aria-live="polite">
        {t("browser.selected", { n: nodes.length })}
      </span>
      {buttons}
      <button
        ref={more}
        type="button"
        className="icon-button"
        aria-haspopup="menu"
        aria-label={t("browser.selection.menu")}
        title={t("browser.selection.menu")}
        onClick={() => more.current && onMenu(more.current)}
      >
        <Icon name="more" size={20} />
      </button>
      <IconButton icon="close" label={t("browser.selection.clear")} onClick={onClear} />
    </div>
  );
});

function focusInput(id: string): void {
  const el = document.getElementById(id);
  if (el instanceof HTMLInputElement) {
    el.focus();
    el.select();
  }
}

/** Het pad boven de map, met vertaalde namen; node: de map zelf (een doel om op los te laten). */
function crumbList(path: readonly FileNode[]): { label: string; href: string; node: FileNode | null }[] {
  if (path.length === 0) return [];
  if (isShared(path[0])) {
    return [
      { label: t("browser.sharedWithMe"), href: "/gedeeld", node: null },
      ...path.map((p) => ({ label: p.name, href: `/map/${p.id}`, node: p })),
    ];
  }
  return path.map((p, i) =>
    i === 0 ? { label: t("browser.myFiles"), href: "/", node: p } : { label: p.name, href: `/map/${p.id}`, node: p },
  );
}
