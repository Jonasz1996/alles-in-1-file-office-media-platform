// /boeken (plugin boeken, docs/boeken.md): de vervanger van Readarr. Een bibliotheek Boeken is een
// map met een map per schrijver en daarin een map per boek (zoals Readarr; losse bestanden mogen
// ook). Bovenaan Bibliotheek (schrijvers en boeken), Gewenst (wat gevolgd wordt en ontbreekt),
// Activiteit (downloads, beheerder) en Kalender (wat net verscheen en wat komt). Een schrijver of
// boek heeft een eigen pagina (Detail.tsx). Toevoegen, zoeken, downloaden, de instellingen en het
// aantal kopieën in het cluster zijn voor een beheerder; lezen en downloaden naar je apparaat
// voor iedereen die de bibliotheek ziet (ook gedeeld).
//
// Adressen: /boeken, /boeken/gewenst, /boeken/activiteit, /boeken/kalender,
// /boeken/schrijver/<id>, /boeken/boek/<id>; ?lijst=boeken voor de boekenlijst, ?bibliotheek=<id>
// om een bibliotheek te kiezen (anders de vorige keuze op dit apparaat).

import { type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useReloadOn } from "../events";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { MenuButton, type MenuItem } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { ActivityView } from "./Activity";
import * as A from "./api";
import { AuthorView, BookView } from "./Detail";
import { AddDialog, ReadarrDialog, SettingsDialog } from "./Dialogs";
import { AuthorsGrid, authorMap, BooksTable, CalendarView, WantedView } from "./Lists";
import {
  FILTERS,
  type Filter,
  filtered,
  HOME,
  type ListTab,
  matches,
  parseView,
  pickLibrary,
  SORTS,
  type Sort,
  sorted,
  todayIso,
  type View,
  viewPath,
} from "./model";
import "./boeken.css";

const STORE = "boeken:bibliotheek";
const TABS = ["bibliotheek", "gewenst", "activiteit", "kalender"] as const satisfies readonly View[];
type Tab = (typeof TABS)[number];

function stored(): string | null {
  try {
    return localStorage.getItem(STORE);
  } catch {
    return null;
  }
}

function store(id: string): void {
  try {
    localStorage.setItem(STORE, id);
  } catch {
    // privévenster zonder opslag: dan alleen voor nu
  }
}

type DialogState = null | "add" | "settings" | "readarr";

export default function BoekenPage({ params }: RouteProps): JSX.Element {
  const view = parseView(params.view);
  const id = params.id ?? null;
  const [o, setO] = useState<A.Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [libParam, setLibParam] = useQueryParam("bibliotheek");
  const [lijst] = useQueryParam("lijst");
  const [pref, setPref] = useState<string | null>(stored);
  const [lib, setLib] = useState<A.LibraryView | null>(null);
  const [libError, setLibError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const today = useMemo(() => todayIso(), []);

  const loadOverview = useCallback(async () => {
    try {
      setO(await A.overview());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const libId = o ? pickLibrary(o.libraries.map((l) => l.id), libParam, pref) : null;
  const ref = o?.libraries.find((l) => l.id === libId) ?? null;

  // Alleen het laatste antwoord telt (snel wisselen van bibliotheek)
  const seq = useRef(0);
  const loadLib = useCallback(async () => {
    const n = ++seq.current;
    if (!libId) {
      setLib(null);
      return;
    }
    try {
      const v = await A.library(libId);
      if (n !== seq.current) return;
      setLib(v);
      setLibError(null);
    } catch (e) {
      if (n === seq.current) setLibError(errorText(e));
    }
  }, [libId]);

  useEffect(() => {
    void loadLib();
  }, [loadLib]);

  const changed = useCallback(() => {
    void loadLib();
    void loadOverview();
  }, [loadLib, loadOverview]);

  useReloadOn((e) => e.type === "boeken", changed, 600);

  /** Een andere bibliotheek: onthouden op dit apparaat; ?bibliotheek= gaat dan weg. */
  const chooseLibrary = useCallback(
    (next: string) => {
      setPref(next);
      store(next);
      if (libParam && libParam !== next) setLibParam(null, { replace: true });
    },
    [libParam, setLibParam],
  );

  const current = lib && lib.id === libId ? lib : null;
  const admin = o?.admin ?? false;

  async function run(what: string, job: () => Promise<void>) {
    setBusy(what);
    try {
      await job();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  const scan = () =>
    run("scan", async () => {
      if (!libId) return;
      const r = await A.scan(libId);
      toast(t("boeken.scanned", { books: r.books, created: r.new_books }), { kind: "ok" });
      changed();
    });

  const searchAll = () =>
    run("searchAll", async () => {
      if (!libId) return;
      const r = await A.searchAll(libId);
      toast(r.books ? t("boeken.searchAllStarted", { n: r.books }) : t("boeken.author.nothingMissing"), { kind: "ok" });
      changed();
    });

  const searchOne = (b: A.Book) =>
    run(`search-${b.id}`, async () => {
      await A.searchNow(b.id);
      toast(t("boeken.book.searchQueued"), { kind: "ok" });
    });

  const dialogs = o && libId && (
    <>
      {dialog === "add" && (
        <AddDialog
          libraries={o.libraries}
          libraryId={libId}
          onClose={() => setDialog(null)}
          onAdded={(href) => {
            setDialog(null);
            changed();
            navigate(href);
          }}
        />
      )}
      {dialog === "settings" && <SettingsDialog overview={o} onClose={() => setDialog(null)} onCopies={changed} />}
      {dialog === "readarr" && (
        <ReadarrDialog libraries={o.libraries} libraryId={libId} onClose={() => setDialog(null)} onDone={changed} />
      )}
    </>
  );

  // De pagina van een schrijver of boek
  if (id && (view === "schrijver" || view === "boek")) {
    return (
      <main className="wide boeken">
        {view === "schrijver" ? (
          <AuthorView id={id} lib={current} admin={admin} today={today} onLibrary={chooseLibrary} onChanged={changed} />
        ) : (
          <BookView id={id} lib={current} admin={admin} onLibrary={chooseLibrary} onChanged={changed} />
        )}
        {dialogs}
      </main>
    );
  }

  const menu = (): MenuItem[] => [
    { id: "scan", label: t("boeken.actions.scan"), icon: "folder", onSelect: () => void scan() },
    { id: "searchAll", label: t("boeken.actions.searchAll"), icon: "search", onSelect: () => void searchAll() },
    { id: "settings", label: t("boeken.actions.settings"), icon: "settings", separatorBefore: true, onSelect: () => setDialog("settings") },
    { id: "readarr", label: t("boeken.actions.readarr"), icon: "download", onSelect: () => setDialog("readarr") },
  ];

  const tab: Tab = view === "schrijver" || view === "boek" ? "bibliotheek" : view;
  return (
    <main className="wide boeken">
      <PageTitle
        actions={
          admin && libId ? (
            <>
              <Button variant="primary" onClick={() => setDialog("add")}>
                {t("boeken.actions.add")}
              </Button>
              <Button icon="folder" busy={busy === "scan"} onClick={() => void scan()}>
                {t("boeken.actions.scan")}
              </Button>
              <MenuButton icon="more" label={t("boeken.actions.more")} items={menu} />
            </>
          ) : undefined
        }
      >
        {t("boeken.title")}
      </PageTitle>
      {error && <p role="alert">{error}</p>}
      {!o && !error && <Skeleton lines={4} />}
      {o && o.libraries.length === 0 && (
        <EmptyState
          icon="document"
          title={t("boeken.noLibrary.title")}
          action={
            <Link to="/media" className="btn">
              {t("boeken.noLibrary.toMedia")}
            </Link>
          }
        >
          <p>{t("boeken.noLibrary.text")}</p>
        </EmptyState>
      )}
      {o && ref && (
        <>
          <Tabs
            label={t("boeken.viewsLabel")}
            current={tab}
            tabs={TABS.filter((v) => v !== "activiteit" || admin).map((v) => ({
              id: v,
              label: t(`boeken.views.${v}`),
              href: viewPath(v),
            }))}
          />
          <LibraryLine overview={o} lib={ref} onChoose={chooseLibrary} />
          {admin && !o.ready && <p className="muted boeken-note">{t("boeken.notReady")}</p>}
          {libError && !current && <p role="alert">{libError}</p>}
          {tab === "activiteit" && admin ? (
            <ActivityView />
          ) : !current ? (
            !libError && <Skeleton lines={6} />
          ) : tab === "gewenst" ? (
            <WantedView lib={current} today={today} admin={admin} onSearch={(b) => void searchOne(b)} onSearchAll={() => void searchAll()} />
          ) : tab === "kalender" ? (
            <CalendarView lib={current} today={today} />
          ) : (
            <LibraryLists lib={current} list={lijst === "boeken" ? "boeken" : "schrijvers"} />
          )}
        </>
      )}
      {dialogs}
    </main>
  );
}

/** De gekozen bibliotheek: kiezen (bij meer dan één), hoeveel erin staat, de kopieën en de map. */
function LibraryLine({
  overview,
  lib,
  onChoose,
}: {
  overview: A.Overview;
  lib: A.LibraryRef;
  onChoose: (id: string) => void;
}): JSX.Element {
  return (
    <div className="boeken-library">
      {overview.libraries.length > 1 && (
        <label>
          {t("boeken.library")}{" "}
          <select value={lib.id} onChange={(e) => onChoose(e.target.value)}>
            {overview.libraries.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <span className="muted">
        {overview.libraries.length === 1 && `${lib.name} · `}
        {t("boeken.authorsCount", { n: lib.authors })} · {t("boeken.booksCount", { n: lib.books })}
        {lib.copies ? ` · ${t("boeken.copies", { n: lib.copies })}` : ""}
        {!lib.mine ? ` · ${t("boeken.shared")}` : ""}
        {" · "}
        <Link to={`/map/${encodeURIComponent(lib.root_id)}`}>{t("boeken.openFolder")}</Link>
      </span>
    </div>
  );
}

/** Bibliotheek: de schrijvers als raster of de boeken als tabel, met zoeken, tonen en sorteren. */
function LibraryLists({ lib, list }: { lib: A.LibraryView; list: ListTab }): JSX.Element {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("author");
  const authors = useMemo(() => authorMap(lib), [lib]);
  const books = useMemo(
    () => sorted(filtered(lib.books, filter), sort, authors).filter((b) => matches(b, authors.get(b.author_id), query)),
    [lib, filter, sort, authors, query],
  );
  return (
    <>
      <Tabs
        label={t("boeken.views.bibliotheek")}
        current={list}
        tabs={[
          { id: "schrijvers", label: t("boeken.tabs.schrijvers"), href: HOME },
          { id: "boeken", label: t("boeken.tabs.boeken"), href: `${HOME}?lijst=boeken` },
        ]}
      />
      <div className="toolbar boeken-toolbar">
        <label className="boeken-search">
          <span className="sr-only">{list === "boeken" ? t("boeken.search") : t("boeken.searchAuthors")}</span>
          <input
            type="search"
            value={query}
            placeholder={list === "boeken" ? t("boeken.search") : t("boeken.searchAuthors")}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        {list === "boeken" && (
          <>
            <label>
              {t("boeken.filter")}{" "}
              <select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
                {FILTERS.map((f) => (
                  <option key={f} value={f}>
                    {t(`boeken.filters.${f}`)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("boeken.sort")}{" "}
              <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
                {SORTS.map((s) => (
                  <option key={s} value={s}>
                    {t(`boeken.sorts.${s}`)}
                  </option>
                ))}
              </select>
            </label>
            <span className="muted" role="status">
              {t("boeken.booksCount", { n: books.length })}
            </span>
          </>
        )}
      </div>
      {lib.unmatched > 0 && <p className="muted boeken-note">{t("boeken.unmatched", { n: lib.unmatched })}</p>}
      {lib.truncated && <p className="boeken-note">{t("boeken.truncated")}</p>}
      {list === "schrijvers" ? (
        <AuthorsGrid authors={lib.authors} query={query} />
      ) : books.length === 0 ? (
        <p className="muted">{lib.books.length === 0 ? t("boeken.emptyBooks") : t("boeken.noMatch")}</p>
      ) : (
        <BooksTable books={books} authors={authors} />
      )}
    </>
  );
}
