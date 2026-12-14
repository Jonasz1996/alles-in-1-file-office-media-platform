// /boeken (plugin boeken, docs/boeken.md): de vervanger van Readarr. Een bibliotheek Boeken is een
// map met een map per schrijver en daarin een map per boek (zoals Readarr; losse bestanden mogen
// ook). Bovenaan Bibliotheek (schrijvers en boeken), Gewenst (wat gevolgd wordt en ontbreekt),
// Activiteit (downloads, beheerder), Kalender (wat net verscheen en wat komt, met een iCal-link) en
// Instellingen (beheerder, Settings.tsx), en voor iedereen Mijn boeken (Mine.tsx: wat je leest,
// gelezen hebt of wilt lezen). Een schrijver of boek heeft een eigen pagina (Detail.tsx); een
// EPUB lees je in de lezer (Reader.tsx, een eigen chunk). Toevoegen, zoeken, downloaden, selecteren (Mass Editor), samenvoegen, ordenen, de
// instellingen en het aantal kopieën in het cluster zijn voor een beheerder; lezen en downloaden
// naar je apparaat voor iedereen die de bibliotheek ziet (ook gedeeld).
//
// Adressen: /boeken, /boeken/mijn, /boeken/gewenst, /boeken/activiteit, /boeken/kalender,
// /boeken/instellingen/<onderdeel>, /boeken/schrijver/<id>, /boeken/boek/<id>,
// /boeken/lezen/<id>?bestand=<bestand>; ?lijst=boeken of
// ?lijst=reeksen voor de boeken of de reeksen, ?bibliotheek=<id> om een bibliotheek te kiezen
// (anders de vorige keuze op dit apparaat).

import { type JSX, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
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
import { AddDialog, ReadarrDialog } from "./Dialogs";
import { AuthorsGrid, authorMap, BooksCovers, BooksTable, CalendarView, SeriesList, WantedView } from "./Lists";
import { BulkBar, type BulkRequest, OrganizeDialog, RemoveDialog, type Selection } from "./Manage";
import { MyBooksView } from "./Mine";
import {
  FILTERS,
  type Filter,
  filtered,
  HOME,
  languagesOf,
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
import { langName } from "./parts";
import { SettingsView } from "./Settings";
import "./boeken.css";

const STORE = "boeken:bibliotheek";
const DISPLAY_STORE = "boeken:weergave";
const TABS = ["bibliotheek", "mijn", "gewenst", "activiteit", "kalender", "instellingen"] as const satisfies readonly View[];
type Tab = (typeof TABS)[number];
/** Alleen voor een beheerder */
const ADMIN_TABS: readonly Tab[] = ["activiteit", "instellingen"];
type Display = "table" | "covers";
/** De lezer (EPUB uitpakken): pas laden als iemand leest */
const Reader = lazy(() => import("./Reader"));

function stored(key = STORE): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function store(id: string, key = STORE): void {
  try {
    localStorage.setItem(key, id);
  } catch {
    // privévenster zonder opslag: dan alleen voor nu
  }
}

type DialogState = null | "add" | "readarr" | "organize";

export default function BoekenPage({ params }: RouteProps): JSX.Element {
  const view = parseView(params.view);
  const id = params.id ?? null;
  const [o, setO] = useState<A.Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [libParam, setLibParam] = useQueryParam("bibliotheek");
  const [lijst] = useQueryParam("lijst");
  const [pref, setPref] = useState<string | null>(() => stored());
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

  const searchAll = (soort: "ontbrekend" | "beter" = "ontbrekend") =>
    run("searchAll", async () => {
      if (!libId) return;
      const r = await A.searchAll(libId, soort);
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
      {dialog === "organize" && <OrganizeDialog libraryId={libId} onClose={() => setDialog(null)} onDone={changed} />}
      {dialog === "readarr" && (
        <ReadarrDialog libraries={o.libraries} libraryId={libId} onClose={() => setDialog(null)} onDone={changed} />
      )}
    </>
  );

  // Een boek lezen: de hele pagina
  if (id && view === "lezen") {
    return (
      <main className="wide boeken">
        <Suspense fallback={<Skeleton lines={8} />}>
          <Reader id={id} />
        </Suspense>
      </main>
    );
  }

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
    { id: "organize", label: t("boeken.organize.action"), icon: "move", onSelect: () => setDialog("organize") },
    {
      id: "settings",
      label: t("boeken.actions.settings"),
      icon: "settings",
      separatorBefore: true,
      onSelect: () => navigate(viewPath("instellingen")),
    },
    { id: "readarr", label: t("boeken.actions.readarr"), icon: "download", onSelect: () => setDialog("readarr") },
  ];

  const tab: Tab =
    view === "schrijver" || view === "boek" || view === "lezen" || (ADMIN_TABS.includes(view as Tab) && o && !admin)
      ? "bibliotheek"
      : (view as Tab);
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
            tabs={TABS.filter((v) => !ADMIN_TABS.includes(v) || admin).map((v) => ({
              id: v,
              label: t(`boeken.views.${v}`),
              href: viewPath(v),
            }))}
          />
          {tab !== "mijn" && <LibraryLine overview={o} lib={ref} onChoose={chooseLibrary} />}
          {admin && !o.ready && tab !== "mijn" && <p className="muted boeken-note">{t("boeken.notReady")}</p>}
          {libError && !current && tab !== "mijn" && <p role="alert">{libError}</p>}
          {tab === "mijn" ? (
            <MyBooksView />
          ) : tab === "activiteit" && admin ? (
            <ActivityView />
          ) : tab === "instellingen" && admin && libId ? (
            <SettingsView overview={o} section={id} libraryId={libId} onChanged={changed} />
          ) : !current ? (
            !libError && <Skeleton lines={6} />
          ) : tab === "gewenst" ? (
            <WantedView
              lib={current}
              today={today}
              admin={admin}
              onSearch={(b) => void searchOne(b)}
              onSearchAll={(soort) => void searchAll(soort)}
            />
          ) : tab === "kalender" ? (
            <CalendarView lib={current} today={today} />
          ) : (
            <LibraryLists
              lib={current}
              admin={admin}
              list={lijst === "boeken" ? "boeken" : lijst === "reeksen" ? "reeksen" : "schrijvers"}
              onChanged={changed}
            />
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

/** Bibliotheek: de schrijvers als raster, de boeken als tabel of kaften, of de reeksen; met
 * zoeken, tonen, sorteren en (beheerder) selecteren om veel tegelijk te wijzigen. */
function LibraryLists({
  lib,
  admin,
  list,
  onChanged,
}: {
  lib: A.LibraryView;
  admin: boolean;
  list: ListTab;
  onChanged: () => void;
}): JSX.Element {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [lang, setLang] = useState<string | null>(null);
  const [sort, setSort] = useState<Sort>("author");
  const [display, setDisplay] = useState<Display>(() => (stored(DISPLAY_STORE) === "covers" ? "covers" : "table"));
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<null | "remove" | "organize">(null);
  const authors = useMemo(() => authorMap(lib), [lib]);
  const languages = useMemo(() => languagesOf(lib.books), [lib]);
  const books = useMemo(
    () => sorted(filtered(lib.books, filter, lang), sort, authors).filter((b) => matches(b, authors.get(b.author_id), query)),
    [lib, filter, lang, sort, authors, query],
  );
  const target = list === "boeken" ? "books" : "authors";

  // Een andere lijst of bibliotheek: een nieuwe selectie
  useEffect(() => {
    setPicked(new Set());
    setSelecting(false);
  }, [list, lib.id]);

  // Alleen wat (nog) bestaat telt mee (na weghalen of samenvoegen)
  const ids = useMemo(
    () => new Set<string>(target === "books" ? lib.books.map((b) => b.id) : lib.authors.map((a) => a.id)),
    [lib, target],
  );
  const chosen = [...picked].filter((id) => ids.has(id));

  const selection: Selection | undefined =
    admin && selecting && list !== "reeksen"
      ? {
          ids: picked,
          toggle: (id, on) =>
            setPicked((prev) => {
              const next = new Set(prev);
              if (on) next.add(id);
              else next.delete(id);
              return next;
            }),
          setAll: (all, on) =>
            setPicked((prev) => {
              const next = new Set(prev);
              for (const id of all) {
                if (on) next.add(id);
                else next.delete(id);
              }
              return next;
            }),
        }
      : undefined;

  async function bulk(r: BulkRequest) {
    if (busy || chosen.length === 0) return;
    if (r.kind !== "bulk") {
      setDialog(r.kind);
      return;
    }
    setBusy(true);
    try {
      const out = await A.bulk({
        library_id: lib.id,
        target,
        ids: chosen,
        action: r.action,
        ...(r.want ? { want: r.want } : {}),
        ...(r.monitor_new ? { monitor_new: r.monitor_new } : {}),
      });
      toast(r.action === "search" ? t("boeken.searchAllStarted", { n: out.changed }) : t("boeken.bulk.done", { n: out.changed }), {
        kind: "ok",
      });
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const chooseDisplay = (d: Display) => {
    setDisplay(d);
    store(d, DISPLAY_STORE);
  };

  const placeholder =
    list === "boeken" ? t("boeken.search") : list === "reeksen" ? t("boeken.searchSeries") : t("boeken.searchAuthors");
  return (
    <>
      <Tabs
        label={t("boeken.views.bibliotheek")}
        current={list}
        tabs={[
          { id: "schrijvers", label: t("boeken.tabs.schrijvers"), href: HOME },
          { id: "boeken", label: t("boeken.tabs.boeken"), href: `${HOME}?lijst=boeken` },
          { id: "reeksen", label: t("boeken.tabs.reeksen"), href: `${HOME}?lijst=reeksen` },
        ]}
      />
      <div className="toolbar boeken-toolbar">
        <label className="boeken-search">
          <span className="sr-only">{placeholder}</span>
          <input type="search" value={query} placeholder={placeholder} onChange={(e) => setQuery(e.target.value)} />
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
            {languages.length > 1 && (
              <label>
                {t("boeken.language")}{" "}
                <select value={lang ?? "*"} onChange={(e) => setLang(e.target.value === "*" ? null : e.target.value)}>
                  <option value="*">{t("boeken.allLanguages")}</option>
                  {languages.map((code) => (
                    <option key={code} value={code}>
                      {langName(code || null)}
                    </option>
                  ))}
                </select>
              </label>
            )}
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
            {!selection && (
              <label>
                {t("boeken.display")}{" "}
                <select value={display} onChange={(e) => chooseDisplay(e.target.value as Display)}>
                  <option value="table">{t("boeken.displays.table")}</option>
                  <option value="covers">{t("boeken.displays.covers")}</option>
                </select>
              </label>
            )}
            <span className="muted" role="status">
              {t("boeken.booksCount", { n: books.length })}
            </span>
          </>
        )}
        {admin && list !== "reeksen" && (
          <Button
            variant={selecting ? "primary" : "default"}
            icon="check"
            aria-pressed={selecting}
            onClick={() => {
              setSelecting((v) => !v);
              setPicked(new Set());
            }}
          >
            {selecting ? t("boeken.selectDone") : t("boeken.select")}
          </Button>
        )}
      </div>
      {selection && (
        <BulkBar target={target} count={chosen.length} busy={busy} onAction={(r) => void bulk(r)} onClear={() => setPicked(new Set())} />
      )}
      {lib.unmatched > 0 && <p className="muted boeken-note">{t("boeken.unmatched", { n: lib.unmatched })}</p>}
      {lib.truncated && <p className="boeken-note">{t("boeken.truncated")}</p>}
      {list === "schrijvers" ? (
        <AuthorsGrid authors={lib.authors} query={query} selection={selection} />
      ) : list === "reeksen" ? (
        <SeriesList lib={lib} query={query} />
      ) : books.length === 0 ? (
        <p className="muted">{lib.books.length === 0 ? t("boeken.emptyBooks") : t("boeken.noMatch")}</p>
      ) : display === "covers" && !selection ? (
        <BooksCovers books={books} authors={authors} />
      ) : (
        <BooksTable books={books} authors={authors} selection={selection} />
      )}
      {dialog === "remove" && (
        <RemoveDialog
          title={
            target === "books" ? t("boeken.remove.titleBooks", { n: chosen.length }) : t("boeken.remove.titleAuthors", { n: chosen.length })
          }
          text={target === "books" ? t("boeken.remove.textBooks") : t("boeken.remove.textAuthors")}
          onClose={() => setDialog(null)}
          onRemove={async (o) => {
            const out = await A.bulk({ library_id: lib.id, target, ids: chosen, action: "delete", files: o.files, exclude: o.exclude });
            toast(t("boeken.bulk.done", { n: out.changed }), { kind: "ok" });
            setDialog(null);
            setPicked(new Set());
            onChanged();
          }}
        />
      )}
      {dialog === "organize" && (
        <OrganizeDialog
          libraryId={lib.id}
          bookIds={target === "books" ? chosen : undefined}
          authorIds={target === "authors" ? chosen : undefined}
          onClose={() => setDialog(null)}
          onDone={onChanged}
        />
      )}
    </>
  );
}
