// De route /studio/:tool? (eigen chunk): alle editors (de plugins met download uit
// api/app/plugins/catalog.py) op één plek. Wat geïnstalleerd is, open je hier; een beheerder
// installeert hier ook, één voor één of alles in één keer (dezelfde API als Beheer → Plugins).
// Een editor openen is dezelfde pagina als in Tools (tools/ToolsPage.tsx, OneTool).

import { type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { setPlugins, usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { toast } from "../ui/toast";
import { findTool, TOOLS, type ToolDef } from "../tools/registry";
import { OneTool } from "../tools/ToolsPage";
import "../tools/tools.css";

/** Wat de beheer-API over een plugin zegt (alleen de velden die deze pagina nodig heeft). */
export interface CraftState {
  id: string;
  installed: boolean;
  enabled: boolean;
  active: boolean;
  state: "ok" | "installing" | "error";
  error: string | null;
  size: number | null;
  progress: [number, number] | null;
}

/** De editors: elke tool die bij een plugin hoort. */
// De editors: tools met een eigen plugin (niet die van de plugin tools, de tools op de server)
export const CRAFTS: readonly ToolDef[] = TOOLS.filter((d) => !!d.plugin && d.plugin !== "tools");

const name = (d: ToolDef) => t(`tools.items.${d.id}.name` as MessageKey);
const desc = (d: ToolDef) => t(`tools.items.${d.id}.desc` as MessageKey);

/** Welke editors "Alles installeren" nog moet doen, in de volgorde van de lijst. */
export function toInstall(states: readonly CraftState[]): string[] {
  const by = new Map(states.map((s) => [s.id, s]));
  return CRAFTS.map((d) => d.plugin as string).filter((id) => {
    const s = by.get(id);
    return !!s && !s.installed && s.state !== "installing";
  });
}

const URL = "/api/v1/admin/plugins";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function useAdminStates(): {
  states: CraftState[] | null;
  reload: () => Promise<CraftState[] | null>;
} {
  const [states, setStates] = useState<CraftState[] | null>(null);
  const reload = useCallback(async () => {
    try {
      const r = await api.request<{ plugins: CraftState[] }>("GET", URL);
      setStates(r.plugins);
      setPlugins(r.plugins.filter((p) => p.active).map((p) => p.id));
      return r.plugins;
    } catch {
      return null; // geen beheerder: alleen openen
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  // Tijdens een download de voortgang volgen
  const installing = states?.some((s) => s.state === "installing") ?? false;
  useEffect(() => {
    if (!installing) return;
    const id = setInterval(() => void reload(), 2000);
    return () => clearInterval(id);
  }, [installing, reload]);
  return { states, reload };
}

/** De editors per soort (UX 1-12); een nieuwe editor zonder soort komt bij "Overig" (misc). */
const GROUPS: [string, string[]][] = [
  ["document", ["doc-edit", "sheet-edit", "slides-edit", "pdf-edit", "layout-edit"]],
  ["image", ["photo-edit", "raw-edit", "vector-edit", "ui-design"]],
  ["video", ["video-edit", "effects-edit", "audio-edit"]],
  ["3d", ["cad-edit", "material-edit", "texture-paint"]],
  ["misc", []],
];
const GROUP_OF = new Map(GROUPS.flatMap(([g, ids]) => ids.map((id) => [id, g] as const)));

function Card({ d, s, on, onInstall }: { d: ToolDef; s?: CraftState; on: boolean; onInstall?: () => void }): JSX.Element {
  const installing = s?.state === "installing";
  return (
    <li className="tools-card-item">
      {on ? (
        <Link to={`/studio/${d.id}`} className="tools-card">
          <Icon name={d.icon} size={20} />
          <span className="tools-card-text">
            <span className="tools-card-name">{name(d)}</span>
            <span className="tools-card-desc muted">{desc(d)}</span>
          </span>
        </Link>
      ) : (
        <div className="tools-card">
          <Icon name={d.icon} size={20} />
          <span className="tools-card-text">
            <span className="tools-card-name">{name(d)}</span>
            <span className="tools-card-desc muted">{desc(d)}</span>
            {installing && s?.progress && (
              <span className="muted">
                <progress value={s.progress[0]} max={s.progress[1] || undefined} />{" "}
                {t("tools.crafts.progress", { done: fmt.bytes(s.progress[0]), total: fmt.bytes(s.progress[1]) })}
              </span>
            )}
            {s?.state === "error" && s.error && <span className="error">{s.error}</span>}
          </span>
          {onInstall && (
            <Button busy={installing} onClick={onInstall}>
              {s?.installed ? t("tools.crafts.enable") : t("tools.crafts.install", { size: fmt.bytes(s?.size ?? 0) })}
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

function Overview(): JSX.Element {
  const plugins = usePlugins();
  const { states, reload } = useAdminStates();
  const [all, setAll] = useState(false);
  const live = useRef(true);
  useEffect(
    () => () => {
      live.current = false;
    },
    [],
  );
  const by = useMemo(() => new Map((states ?? []).map((s) => [s.id, s])), [states]);
  const admin = states !== null;
  const on = (d: ToolDef) => plugins?.has(d.plugin as string) ?? false;
  const shown = admin ? CRAFTS : CRAFTS.filter(on);

  async function install(id: string): Promise<boolean> {
    const s = by.get(id);
    try {
      await api.request("POST", `${URL}/${id}/${s?.installed ? "enable" : "install"}`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      return false;
    }
    await reload();
    return true;
  }

  // Alles installeren: één tegelijk (de server haalt elk zip-bestand op), wachten tot hij klaar is
  async function installAll(): Promise<void> {
    if (!states) return;
    setAll(true);
    try {
      for (const id of toInstall(states)) {
        if (!live.current || !(await install(id))) break;
        for (;;) {
          await sleep(2000);
          const now = await reload();
          const s = now?.find((p) => p.id === id);
          if (!live.current || !s || s.state !== "installing") break;
        }
      }
    } finally {
      if (live.current) setAll(false);
    }
  }

  const missing = states ? toInstall(states).length : 0;
  return (
    <main className="wide tools-page">
      <PageTitle
        actions={
          admin && missing > 0 ? (
            <Button variant="primary" busy={all} onClick={() => void installAll()}>
              {t("tools.crafts.installAll", { n: missing })}
            </Button>
          ) : undefined
        }
      >
        {t("tools.crafts.title")}
      </PageTitle>
      <p className="tools-intro muted">{t(admin ? "tools.crafts.introAdmin" : "tools.crafts.intro")}</p>
      {shown.length === 0 ? (
        <p>{t("tools.crafts.none")}</p>
      ) : (
        GROUPS.map(([g]) => {
          const list = shown.filter((d) => (GROUP_OF.get(d.id) ?? "misc") === g);
          const torrents = g === "video" && admin && plugins?.has("tpb") && plugins.has("mediabeheer");
          if (list.length === 0 && !torrents) return null;
          return (
            <section key={g} className="tools-section" aria-labelledby={`studio-${g}`}>
              <h2 id={`studio-${g}`}>{t(`tools.crafts.groups.${g}` as MessageKey)}</h2>
              <ul className="tools-grid">
                {list.map((d) => (
                  <Card
                    key={d.id}
                    d={d}
                    s={by.get(d.plugin as string)}
                    on={on(d)}
                    onInstall={admin ? () => void install(d.plugin as string) : undefined}
                  />
                ))}
                {torrents && (
                  <li className="tools-card-item">
                    <Link to="/media/torrents" className="tools-card">
                      <Icon name="download" size={20} />
                      <span className="tools-card-text">
                        <span className="tools-card-name">{t("tools.crafts.torrents")}</span>
                        <span className="tools-card-desc">{t("tools.crafts.torrentsDesc")}</span>
                      </span>
                    </Link>
                  </li>
                )}
              </ul>
            </section>
          );
        })
      )}
    </main>
  );
}

export default function CraftsPage(props: RouteProps): JSX.Element {
  const d = props.params.tool ? findTool(props.params.tool) : undefined;
  if (d && CRAFTS.includes(d)) {
    return <OneTool key={d.id} d={d} back="/studio" backLabel={t("tools.crafts.back")} />;
  }
  return <Overview />;
}
