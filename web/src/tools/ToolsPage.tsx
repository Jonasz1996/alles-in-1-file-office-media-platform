// De route /tools/:tool? (één chunk; elke tool laadt apart): zonder tool het overzicht met
// zoeken, de snelkoppelingen en de tools per groep; met tool die ene tool.

import { type ComponentType, type JSX, useEffect, useMemo, useState } from "react";
import { errorText, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { CATEGORIES, findTool, TOOLS, type ToolDef } from "./registry";
import { ShortcutsSection } from "./Shortcuts";
import "./tools.css";

const name = (d: ToolDef) => t(`tools.items.${d.id}.name` as MessageKey);
const desc = (d: ToolDef) => t(`tools.items.${d.id}.desc` as MessageKey);

function fold(s: string): string {
  return s
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();
}

function ToolCard({ d }: { d: ToolDef }): JSX.Element {
  return (
    <li>
      <Link to={`/tools/${d.id}`} className="tools-card">
        <Icon name={d.icon} size={20} />
        <span className="tools-card-text">
          <span className="tools-card-name">{name(d)}</span>
          <span className="tools-card-desc muted">{desc(d)}</span>
        </span>
      </Link>
    </li>
  );
}

function Overview(): JSX.Element {
  const [q, setQ] = useState("");
  const hits = useMemo(() => {
    const words = fold(q).split(/\s+/).filter(Boolean);
    if (!words.length) return null;
    return TOOLS.filter((d) => {
      const hay = fold(`${name(d)} ${desc(d)} ${d.keywords} ${d.id}`);
      return words.every((w) => hay.includes(w));
    });
  }, [q]);
  return (
    <main className="wide tools-page">
      <PageTitle>{t("tools.title")}</PageTitle>
      <p className="tools-intro muted">{t("tools.intro")}</p>
      <input
        type="search"
        className="tools-search"
        value={q}
        placeholder={t("tools.search")}
        aria-label={t("tools.search")}
        onChange={(e) => setQ(e.target.value)}
      />
      {hits ? (
        hits.length ? (
          <ul className="tools-grid">
            {hits.map((d) => (
              <ToolCard key={d.id} d={d} />
            ))}
          </ul>
        ) : (
          <p>{t("tools.noMatch", { q })}</p>
        )
      ) : (
        <>
          <ShortcutsSection />
          {CATEGORIES.map((c) => (
            <section key={c} className="tools-section" aria-labelledby={`tools-cat-${c}`}>
              <h2 id={`tools-cat-${c}`}>{t(`tools.cats.${c}`)}</h2>
              <ul className="tools-grid">
                {TOOLS.filter((d) => d.cat === c).map((d) => (
                  <ToolCard key={d.id} d={d} />
                ))}
              </ul>
            </section>
          ))}
        </>
      )}
    </main>
  );
}

function OneTool({ d }: { d: ToolDef }): JSX.Element {
  const [Comp, setComp] = useState<ComponentType | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    d.load().then(
      (c) => live && setComp(() => c),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [d]);
  return (
    <main className="wide tools-page">
      <Link to="/tools" className="tools-back">
        <Icon name="chevron-left" size={16} />
        {t("tools.back")}
      </Link>
      <PageTitle>{name(d)}</PageTitle>
      <p className="tools-intro muted">{desc(d)}</p>
      <div className="tools-tool">{error ? <p role="alert">{error}</p> : Comp ? <Comp /> : <Spinner />}</div>
    </main>
  );
}

export default function ToolsPage(props: RouteProps): JSX.Element {
  const d = props.params.tool ? findTool(props.params.tool) : undefined;
  if (props.params.tool && !d) return <Overview />;
  return d ? <OneTool key={d.id} d={d} /> : <Overview />;
}
