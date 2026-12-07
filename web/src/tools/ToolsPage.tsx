// De route /tools/:tool? (één chunk; elke tool laadt apart): zonder tool het overzicht met
// zoeken, de snelkoppelingen en de tools per groep; met tool die ene tool.

import { type ComponentType, type JSX, useEffect, useMemo, useRef, useState } from "react";
import { errorText, loadAreaIn, locale, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { IconButton } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { useShortcuts } from "../ui/keys";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { usePlugins } from "../plugins";
import { CATEGORIES, findTool, isEditor, isTab, TABS, tabOf, type ToolDef, type ToolTab, visibleTools } from "./registry";
import { Tabs } from "../ui/Tabs";
import { pushRecent, toggleFavorite, useToolPrefs } from "./prefs";
import { score } from "./lib/fuzzy";
import { ShortcutsSection } from "./Shortcuts";
import { HINT_ID } from "./EditorHint";
import "./tools.css";
import { SaveHost } from "./cloud";

const name = (d: ToolDef) => t(`tools.items.${d.id}.name` as MessageKey);
const desc = (d: ToolDef) => t(`tools.items.${d.id}.desc` as MessageKey);

function fold(s: string): string {
  return s
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();
}

function Star({ d, on }: { d: ToolDef; on: boolean }): JSX.Element {
  return (
    <IconButton
      icon="star"
      className={on ? "ghost tools-star on" : "ghost tools-star"}
      pressed={on}
      label={t(on ? "tools.favoriteRemove" : "tools.favoriteAdd", { name: name(d) })}
      onClick={() => toggleFavorite(d.id)}
    />
  );
}

function ToolCard({ d, fav }: { d: ToolDef; fav: boolean }): JSX.Element {
  return (
    <li className="tools-card-item">
      <Link to={`/tools/${d.id}`} className="tools-card">
        <Icon name={d.icon} size={20} />
        <span className="tools-card-text">
          <span className="tools-card-name">{name(d)}</span>
          <span className="tools-card-desc muted">{desc(d)}</span>
        </span>
      </Link>
      <Star d={d} on={fav} />
    </li>
  );
}

function Grid({ tools, favs }: { tools: ToolDef[]; favs: string[] }): JSX.Element {
  return (
    <ul className="tools-grid">
      {tools.map((d) => (
        <ToolCard key={d.id} d={d} fav={favs.includes(d.id)} />
      ))}
    </ul>
  );
}

function Section({ id, title, tools, favs }: { id: string; title: string; tools: ToolDef[]; favs: string[] }): JSX.Element {
  return (
    <section className="tools-section" aria-labelledby={`tools-cat-${id}`}>
      <h2 id={`tools-cat-${id}`}>{title}</h2>
      <Grid tools={tools} favs={favs} />
    </section>
  );
}

const byIds = (ids: string[]): ToolDef[] => ids.map((id) => findTool(id)).filter((d): d is ToolDef => !!d);

/** Naam en omschrijving van elke tool in de andere taal (nl <-> en), pas geladen bij de eerste
 * zoekopdracht: wie "merge" typt in het Nederlands vindt PDF samenvoegen ook. */
function useOtherLanguage(active: boolean): Record<string, string> {
  const [other, setOther] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!active) return;
    let live = true;
    loadAreaIn("tools", locale() === "nl" ? "en" : "nl").then((m) => {
      const items = (m as { items?: Record<string, { name?: string; desc?: string }> } | null)?.items ?? {};
      if (live) setOther(Object.fromEntries(Object.entries(items).map(([id, x]) => [id, `${x.name ?? ""} ${x.desc ?? ""}`])));
    });
    return () => {
      live = false;
    };
  }, [active]);
  return other;
}

const LAST_TAB = "tools.tab";

/** Het tabblad van de vorige keer (in deze browser), anders Converteren. */
function lastTab(): ToolTab {
  try {
    const v = localStorage.getItem(LAST_TAB) ?? undefined;
    return isTab(v) ? v : "converteren";
  } catch {
    return "converteren";
  }
}

function Overview({ tab }: { tab: ToolTab }): JSX.Element {
  const [q, setQ] = useState("");
  useEffect(() => {
    try {
      localStorage.setItem(LAST_TAB, tab);
    } catch {
      /* privévenster: dan niet onthouden */
    }
  }, [tab]);
  const other = useOtherLanguage(q.trim() !== "");
  const { favorites, recent } = useToolPrefs();
  const search = useRef<HTMLInputElement>(null);
  const plugins = usePlugins();
  // De editors (plugins) staan in Studio (/studio), niet nog eens hier. De tools van de plugin
  // `tools` (PDF, omzetten, ...) wel: die vielen hier weg sinds de opsplitsing in plugins.
  const all = useMemo(() => visibleTools(plugins).filter((d) => !isEditor(d)), [plugins]);
  const tools = useMemo(() => all.filter((d) => tabOf(d) === tab), [all, tab]);
  const shown = (ids: string[]) => byIds(ids).filter((d) => tools.includes(d));
  useShortcuts([{ combo: "/", label: t("tools.searchKey"), run: () => search.current?.focus() }]);
  const hits = useMemo(() => {
    const words = fold(q).split(/\s+/).filter(Boolean);
    if (!words.length) return null;
    // Exacte treffers eerst, dan die met een tikfout (lib/fuzzy.ts)
    // Zoeken gaat over alle tabbladen
    return all.map((d) => ({ d, s: score(fold(`${name(d)} ${desc(d)} ${d.keywords} ${d.id} ${other[d.id] ?? ""}`), words) }))
      .filter((x) => x.s > 0)
      .sort((x, y) => y.s - x.s)
      .map((x) => x.d);
  }, [q, other, all]);
  return (
    <main className="wide tools-page">
      <PageTitle>{t("tools.title")}</PageTitle>
      <p className="tools-intro muted">
        {t("tools.intro")} <Link to="/studio">{t("tools.inStudio")}</Link>
      </p>
      <Tabs
        label={t("tools.tabsLabel")}
        current={tab}
        tabs={TABS.map((id) => ({ id, label: t(`tools.tabs.${id}`), href: `/tools/${id}` }))}
      />
      <input
        ref={search}
        type="search"
        className="tools-search"
        aria-keyshortcuts="/"
        value={q}
        placeholder={t("tools.search")}
        aria-label={t("tools.search")}
        onChange={(e) => setQ(e.target.value)}
      />
      {hits ? (
        hits.length ? (
          <Grid tools={hits} favs={favorites} />
        ) : (
          <p>{t("tools.noMatch", { q })}</p>
        )
      ) : (
        <>
          {favorites.length > 0 && (
            <Section id="favorites" title={t("tools.favorites")} tools={shown(favorites)} favs={favorites} />
          )}
          {recent.some((id) => !favorites.includes(id)) && (
            <Section
              id="recent"
              title={t("tools.recent")}
              tools={shown(recent.filter((id) => !favorites.includes(id)))}
              favs={favorites}
            />
          )}
          {tab === "it-tools" && <ShortcutsSection />}
          {CATEGORIES.map((c) => (
            tools.some((d) => d.cat === c) && (
              <Section key={c} id={c} title={t(`tools.cats.${c}`)} tools={tools.filter((d) => d.cat === c)} favs={favorites} />
            )
          ))}
        </>
      )}
    </main>
  );
}

/** Een editor (plugin) op volledig scherm: het iframe in de tool. */
function fullscreen(box: HTMLElement | null): void {
  const frame = box?.querySelector("iframe");
  frame?.requestFullscreen?.().catch(() => {});
}

/** Eén tool, met een link terug (ook gebruikt door /studio: crafts/CraftsPage.tsx). Een editor
 * (een tool van een plugin) krijgt de hele breedte en een knop Volledig scherm. */
export function OneTool({ d, back = `/tools/${tabOf(d)}`, backLabel }: { d: ToolDef; back?: string; backLabel?: string }): JSX.Element {
  const [Comp, setComp] = useState<ComponentType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { favorites } = useToolPrefs();
  const box = useRef<HTMLDivElement>(null);
  const editor = isEditor(d);
  useEffect(() => {
    pushRecent(d.id);
    let live = true;
    d.load().then(
      (c) => live && setComp(() => c),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [d]);
  const star = <Star d={d} on={favorites.includes(d.id)} />;
  if (editor) {
    // Eén kopregel (terug, titel, uitleg, knoppen): de editor eronder krijgt de rest van het scherm
    return (
      <main className="tools-page tools-editor-page">
        <div className="tools-editor-head">
          <Link to={back} className="tools-back">
            <Icon name="chevron-left" size={16} />
            {backLabel ?? t(`tools.tabs.${tabOf(d)}`)}
          </Link>
          <PageTitle
            actions={
              <>
                {Comp && <IconButton icon="fullscreen" label={t("tools.fullscreen")} onClick={() => fullscreen(box.current)} />}
                {star}
              </>
            }
          >
            {name(d)}
          </PageTitle>
          <p id={HINT_ID} className="tools-editor-hint muted" />
        </div>
        <div className="tools-tool" ref={box}>{error ? <p role="alert">{error}</p> : Comp ? <Comp /> : <Spinner />}</div>
      </main>
    );
  }
  return (
    <main className="wide tools-page">
      <Link to={back} className="tools-back">
        <Icon name="chevron-left" size={16} />
        {backLabel ?? t(`tools.tabs.${tabOf(d)}`)}
      </Link>
      <PageTitle actions={star}>{name(d)}</PageTitle>
      <p className="tools-intro muted">{desc(d)}</p>
      <div className="tools-tool" ref={box}>{error ? <p role="alert">{error}</p> : Comp ? <Comp /> : <Spinner />}</div>
      <SaveHost />
    </main>
  );
}

export default function ToolsPage(props: RouteProps): JSX.Element {
  const param = props.params.tool;
  if (isTab(param)) return <Overview tab={param} />;
  const d = param ? findTool(param) : undefined;
  return d ? <OneTool key={d.id} d={d} /> : <Overview tab={lastTab()} />;
}
