// De route /inzichten/:id? (plugin inzichten, docs/inzichten.md): links de dashboards, rechts
// het gekozen dashboard met zijn tegels. Jonas 8-12 ("inzichten naar beheer"): voor een beheerder
// staat het in Beheer → Inzichten (/beheer/inzichten/:id?, AdminInsights); /inzichten stuurt een
// beheerder daarheen, met de query (Analyseren in Inzichten: ?bron=). Een gewone gebruiker houdt
// /inzichten, zonder plek in het menu (Bestanden → Analyseren in Inzichten, Ga naar). Bovenaan
// de filters (periode, gebruiker) en een kruisfilter: klik op een staaf of taartstuk en elke
// tegel met die indeling filtert erop, zoals in Power BI. Eigen dashboards kun je bewerken; een
// standaard of gedeeld dashboard kopiëren.

import "./insights.css";
import { type JSX, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { api, type User } from "../api";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, locale, t } from "../i18n";
import { navigate, type RouteProps, useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { AlertsDialog } from "./AlertsDialog";
import {
  type Dashboard,
  type Firing,
  type DashboardSummary,
  insightsApi,
  isError,
  type Query,
  type QueryError,
  type Result,
  FILE_PREFIX,
  type SourceDef,
  PERIODS,
  type Tile,
  toCsv,
} from "./api";
import { ChartView, keyText } from "./charts";
import { label, value } from "./format";
import { TileEditor } from "./TileEditor";

const ROW = 64;
const GAP = 12;
const REFRESH_MS = 60_000;


interface Cross {
  dim: string;
  value: string;
}

/** De vraag van een tegel met de filters van het dashboard erin. */
export function effective(
  tile: Tile,
  source: SourceDef | undefined,
  o: { hours: number | null | undefined; userId: string | null; cross: Cross | null },
): Query {
  const q: Query = { ...tile.query, filters: { ...(tile.query.filters ?? {}) } };
  if (!tile.own_period && o.hours !== undefined && o.hours !== null) q.hours = o.hours;
  if (o.userId && source?.per_user) q.user_id = o.userId;
  if (o.cross && source?.dims.some((d) => d.key === o.cross?.dim)) {
    q.filters = { ...q.filters, [o.cross.dim]: [o.cross.value] };
  }
  return q;
}

function ordered(tiles: readonly Tile[]): Tile[] {
  return [...tiles].sort((a, b) => a.y - b.y || a.x - b.x);
}

function relayout(tiles: readonly Tile[]): Tile[] {
  return tiles.map((tile, i) => ({ ...tile, y: i, x: 0 }));
}

const ADMIN_BASE = "/beheer/inzichten";

/** De kop van het dashboard: de paginakop, of in Beheer een kop onder die van Beheer. */
function BoardTitle({ embedded, actions, children }: { embedded: boolean; actions?: ReactNode; children: string }): JSX.Element {
  if (!embedded) return <PageTitle actions={actions}>{children}</PageTitle>;
  return (
    <div className="page-title ins-title">
      <h2>{children}</h2>
      {actions && <div className="page-title-actions">{actions}</div>}
    </div>
  );
}

/** /inzichten: een beheerder gaat naar Beheer → Inzichten (zelfde dashboard, zelfde query). */
export default function InsightsPage({ params }: RouteProps): JSX.Element | null {
  const me = useCurrentUser();
  const admin = me?.role === "admin";
  useEffect(() => {
    if (admin) navigate(`${ADMIN_BASE}${params.id ? `/${params.id}` : ""}${window.location.search}`, { replace: true });
  }, [admin, params.id]);
  if (admin) return null;
  return <Insights params={params} />;
}

/** Beheer → Inzichten (Beheer.tsx): dezelfde pagina, onder de tabbladen van Beheer. */
export function AdminInsights({ params }: RouteProps): JSX.Element {
  return <Insights params={params} embedded />;
}

function Insights({ params, embedded = false }: RouteProps & { embedded?: boolean }): JSX.Element {
  const base = embedded ? ADMIN_BASE : "/inzichten";
  const Root = embedded ? "div" : "main";
  const me = useCurrentUser();
  const admin = me?.role === "admin";
  const [list, setList] = useState<DashboardSummary[] | null>(null);
  const [builtIn, setBuiltIn] = useState<SourceDef[]>([]);
  // Eigen bestanden die tegels als bron gebruiken: per bron, bij het eerste gebruik geladen
  const [files, setFiles] = useState<ReadonlyMap<string, SourceDef | null>>(new Map());
  const [fromFile, setFromFile] = useQueryParam("bron");
  const [board, setBoard] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [period, setPeriod] = useState<string>("");
  const [userId, setUserId] = useState<string | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [cross, setCross] = useState<Cross | null>(null);
  const [results, setResults] = useState<(Result | QueryError)[] | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Tile[]>([]);
  const [tileDialog, setTileDialog] = useState<Tile | "new" | null>(null);
  const [tick, setTick] = useState(0);
  const [firing, setFiring] = useState<Firing[]>([]);
  const [alertsOpen, setAlertsOpen] = useState(false);

  const loadList = useCallback(async () => {
    const found = await insightsApi.dashboards();
    setList(found);
    return found;
  }, []);

  useEffect(() => {
    Promise.all([loadList(), insightsApi.sources()])
      .then(([, s]) => setBuiltIn(s))
      .catch((e) => setError(errorText(e)));
    if (admin) api.users().then(setUsers, () => {});
  }, [admin, loadList]);

  const id = params.id ?? list?.[0]?.id ?? null;
  useEffect(() => {
    if (!id) return;
    let stop = false;
    setBoard(null);
    setResults(null);
    setEditing(false);
    setCross(null);
    setPeriod("");
    insightsApi.dashboard(id).then(
      (d) => !stop && setBoard(d),
      (e) => !stop && setError(errorText(e)),
    );
    return () => {
      stop = true;
    };
  }, [id]);

  // Vanuit Bestanden ("Analyseren in Inzichten"): een nieuw dashboard voor dat bestand
  useEffect(() => {
    if (!fromFile) return;
    insightsApi.fromFile(fromFile).then(
      async (made) => {
        await loadList();
        navigate(`${base}/${made.id}`, { replace: true });
      },
      (e) => {
        toast(errorText(e), { kind: "error" });
        setFromFile(null, { replace: true });
      },
    );
  }, [fromFile, loadList, setFromFile]);

  const tiles = useMemo(() => ordered(editing ? draft : (board?.tiles ?? [])), [editing, draft, board]);

  useEffect(() => {
    const missing = [...new Set(tiles.map((tile) => tile.query.source))].filter(
      (key) => key.startsWith(FILE_PREFIX) && !files.has(key),
    );
    if (!missing.length) return;
    setFiles((m) => new Map([...m, ...missing.map((key) => [key, null] as const)]));
    for (const key of missing) {
      insightsApi.fileSource(key.slice(FILE_PREFIX.length)).then(
        (def) => setFiles((m) => new Map(m).set(key, def)),
        () => {}, // De tegel zelf zegt wat er mis is (geen toegang, geen tabel)
      );
    }
  }, [tiles, files]);

  const sources = useMemo(
    () => [...builtIn, ...[...files.values()].filter((s): s is SourceDef => s !== null)],
    [builtIn, files],
  );
  const byKey = useMemo(() => new Map(sources.map((s) => [s.key, s])), [sources]);
  const hours = period === "" ? board?.filters.hours : period === "all" ? null : Number(period);
  const queries = useMemo(
    () => tiles.map((tile) => effective(tile, byKey.get(tile.query.source), { hours, userId, cross })),
    [tiles, byKey, hours, userId, cross],
  );

  useEffect(() => {
    if (!board || !queries.length) {
      setResults([]);
      return;
    }
    let stop = false;
    insightsApi.queries(queries).then(
      (r) => !stop && setResults(r.results),
      (e) => !stop && setError(errorText(e)),
    );
    return () => {
      stop = true;
    };
  }, [board, queries, tick]);

  // Wat nu overschreden is (alleen de beheerder), bij elke ververs-ronde
  useEffect(() => {
    if (!admin) return;
    insightsApi.alerts().then(
      (a) => setFiring(a.firing),
      () => {},
    );
  }, [admin, tick, alertsOpen]);

  // Vernieuwen zolang de pagina zichtbaar is (de server houdt 60 s een cache)
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick((n) => n + 1);
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, []);

  const pick = (tile: Tile) => {
    const dim = tile.query.group;
    if (!dim || dim === "time") return undefined;
    return (value: string) => setCross((c) => (c && c.dim === dim && c.value === value ? null : { dim, value }));
  };

  const crossLabel = useMemo(() => {
    if (!cross) return null;
    for (const s of sources) {
      const d = s.dims.find((x) => x.key === cross.dim);
      if (d) return label(d);
    }
    return cross.dim;
  }, [cross, sources]);

  async function copy() {
    if (!board) return;
    const name = await prompt({
      title: t("insights.actions.copy"),
      label: t("insights.editor.name"),
      initial: t("insights.editor.copyName", { name: board.name }),
      confirm: t("insights.editor.save"),
    });
    if (!name) return;
    try {
      const made = await insightsApi.create({ name, copy_of: board.id });
      await loadList();
      navigate(`${base}/${made.id}`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function newBoard() {
    const name = await prompt({
      title: t("insights.actions.newDashboard"),
      label: t("insights.editor.name"),
      initial: t("insights.editor.newName"),
      confirm: t("insights.editor.save"),
    });
    if (!name) return;
    try {
      const made = await insightsApi.create({ name });
      await loadList();
      navigate(`${base}/${made.id}`);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function save(patch: Partial<Pick<Dashboard, "name" | "shared">> = {}, next: Tile[] = draft) {
    if (!board) return;
    try {
      const saved = await insightsApi.save(board.id, {
        name: patch.name ?? board.name,
        shared: patch.shared ?? board.shared,
        tiles: relayout(ordered(next)),
        filters: board.filters,
      });
      setBoard(saved);
      setDraft(saved.tiles);
      if (patch.name || patch.shared !== undefined) await loadList();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function rename() {
    if (!board) return;
    const name = await prompt({
      title: t("insights.actions.rename"),
      label: t("insights.editor.name"),
      initial: board.name,
      confirm: t("insights.editor.save"),
    });
    if (name) await save({ name }, board.tiles);
  }

  async function remove() {
    if (!board) return;
    const ok = await confirm({
      title: t("insights.actions.delete"),
      message: t("insights.actions.deleteConfirm", { name: board.name }),
      confirm: t("insights.actions.delete"),
      danger: true,
    });
    if (!ok) return;
    try {
      await insightsApi.remove(board.id);
      const left = await loadList();
      toast(t("insights.deleted"));
      navigate(`${base}/${left[0]?.id ?? ""}`, { replace: true });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  function change(tileId: string, f: (tile: Tile) => Tile | null) {
    setDraft((d) => {
      const list = ordered(d);
      const out: Tile[] = [];
      for (const tile of list) {
        const n = tile.id === tileId ? f(tile) : tile;
        if (n) out.push(n);
      }
      return relayout(out);
    });
  }

  function move(tileId: string, by: number) {
    setDraft((d) => {
      const list = ordered(d);
      const i = list.findIndex((x) => x.id === tileId);
      const j = i + by;
      if (i < 0 || j < 0 || j >= list.length) return d;
      [list[i], list[j]] = [list[j], list[i]];
      return relayout(list);
    });
  }

  function download(tile: Tile, result: Result) {
    const name = (tile.title || board?.name || "inzichten").replace(/[\\/:*?"<>|]+/g, "-");
    const csv = toCsv(
      result,
      { key: t("insights.csvKey"), series: t("insights.editor.split"), value: t("insights.csvValue") },
      locale() === "nl",
    );
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `${name}.csv`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  if (error && !board) {
    return (
      <Root className={embedded ? "ins-page" : "wide ins-page"}>
        <BoardTitle embedded={embedded}>{t("insights.title")}</BoardTitle>
        <p role="alert">{error}</p>
      </Root>
    );
  }
  if (!list) return <Spinner label={t("insights.loading")} />;

  const groups: { title: string; items: DashboardSummary[] }[] = [
    { title: t("insights.standard"), items: list.filter((d) => d.standard) },
    { title: t("insights.mine"), items: list.filter((d) => !d.standard && d.mine) },
    { title: t("insights.shared"), items: list.filter((d) => !d.standard && !d.mine) },
  ];

  const actions = board && (
    <>
      {board.mine && !editing && (
        <Button
          icon="settings"
          onClick={() => {
            setDraft(board.tiles);
            setEditing(true);
          }}
        >
          {t("insights.actions.edit")}
        </Button>
      )}
      {editing && (
        <>
          <Button icon="new-folder" onClick={() => setTileDialog("new")}>
            {t("insights.actions.addTile")}
          </Button>
          <Button
            variant="primary"
            icon="check"
            onClick={async () => {
              await save();
              setEditing(false);
              toast(t("insights.saved"));
            }}
          >
            {t("insights.actions.done")}
          </Button>
        </>
      )}
      {!editing && (
        <Button icon="copy" onClick={copy}>
          {t("insights.actions.copy")}
        </Button>
      )}
      {board.mine && !editing && <IconButton icon="rename" label={t("insights.actions.rename")} onClick={rename} />}
      {board.mine && admin && !editing && (
        <Button icon="share" aria-pressed={board.shared} onClick={() => save({ shared: !board.shared }, board.tiles)}>
          {t("insights.actions.share")}
        </Button>
      )}
      {board.mine && !editing && <IconButton icon="trash" label={t("insights.actions.delete")} onClick={remove} />}
      {admin && !editing && (
        <Button icon="bell" onClick={() => setAlertsOpen(true)}>
          {t("insights.alerts.button")}
        </Button>
      )}
    </>
  );

  return (
    <Root className={embedded ? "ins-page" : "wide ins-page"}>
      <nav className="ins-side" aria-label={t("insights.dashboards")}>
        {groups.map((g) =>
          g.items.length ? (
            <section key={g.title}>
              <h2>{g.title}</h2>
              <ul>
                {g.items.map((d) => (
                  <li key={d.id}>
                    <a
                      href={`${base}/${d.id}`}
                      aria-current={d.id === id ? "page" : undefined}
                      onClick={(e) => {
                        e.preventDefault();
                        navigate(`${base}/${d.id}`);
                      }}
                    >
                      {d.name}
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          ) : null,
        )}
        <Button variant="ghost" icon="new-folder" onClick={newBoard}>
          {t("insights.actions.newDashboard")}
        </Button>
      </nav>
      <div className="ins-main">
        <BoardTitle embedded={embedded} actions={actions}>
          {board?.name ?? t("insights.title")}
        </BoardTitle>
        <div className="ins-filters">
          <label>
            {t("insights.period.label")}
            <select value={period} onChange={(e) => setPeriod(e.target.value)}>
              <option value="">
                {board?.filters.hours
                  ? t(`insights.period.${PERIODS.find((p) => p.hours === board.filters.hours)?.key ?? "d30"}` as "insights.period.d30")
                  : t("insights.period.own")}
              </option>
              {PERIODS.map((p) => (
                <option key={p.key} value={String(p.hours)}>
                  {t(`insights.period.${p.key}` as "insights.period.d30")}
                </option>
              ))}
            </select>
          </label>
          {admin && users.length > 1 && (
            <label>
              {t("insights.user.label")}
              <select value={userId ?? ""} onChange={(e) => setUserId(e.target.value || null)}>
                <option value="">{t("insights.user.all")}</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.display_name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {cross && (
            <Button variant="ghost" icon="close" onClick={() => setCross(null)}>
              {t("insights.filter.active", { dim: crossLabel ?? cross.dim, value: keyText(cross.value) })}
            </Button>
          )}
          <IconButton icon="restore" label={t("insights.actions.refresh")} onClick={() => setTick((n) => n + 1)} />
        </div>
        {firing.length > 0 && (
          <div className="ins-firing" role="status">
            <strong>{t("insights.alerts.firing")}</strong>
            <ul>
              {firing.map((f) => {
                const unit = byKey.get("systeem")?.measures.find((m) => m.key === f.metric)?.unit;
                return (
                  <li key={`${f.rule}|${f.node}`}>
                    {t("insights.alerts.item", {
                      name: f.name,
                      node: f.node && f.node !== "*" ? t("insights.alerts.on_node", { node: f.node }) : "",
                      value: unit ? value(f.value, unit) : fmt.number(f.value, { maximumFractionDigits: 1 }),
                      since: fmt.relative(f.since),
                    })}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {!board ? (
          <Spinner label={t("insights.loading")} />
        ) : !tiles.length ? (
          <EmptyState icon="grid" title={t("insights.empty")}>
            {board.mine && !editing && t("insights.intro")}
          </EmptyState>
        ) : (
          <div className="ins-grid" style={{ gridAutoRows: `${ROW}px`, gap: `${GAP}px` }}>
            {tiles.map((tile, i) => {
              const r = results?.[i];
              const height = tile.h * ROW + (tile.h - 1) * GAP - 60;
              return (
                <section
                  key={tile.id}
                  className={`ins-tile ins-tile-${tile.chart}`}
                  style={{ gridColumn: `span ${tile.w}`, gridRow: `span ${tile.h}` }}
                  aria-label={tile.title}
                >
                  <header>
                    <h3>{tile.title || label(byKey.get(tile.query.source)?.measures.find((m) => m.key === tile.query.measure) ?? { label: "", label_en: "" })}</h3>
                    {!editing && r && !isError(r) && (
                      <IconButton icon="download" label={t("insights.actions.csv")} className="ins-tile-csv" onClick={() => download(tile, r)} />
                    )}
                    {editing && (
                      <div className="ins-tile-tools">
                        <IconButton icon="chevron-left" label={t("insights.actions.moveUp")} onClick={() => move(tile.id, -1)} />
                        <IconButton icon="chevron-right" label={t("insights.actions.moveDown")} onClick={() => move(tile.id, 1)} />
                        <IconButton icon="zoom-out" label={t("insights.actions.narrower")}
                          onClick={() => change(tile.id, (x) => ({ ...x, w: Math.max(2, x.w - 1) }))} />
                        <IconButton icon="zoom-in" label={t("insights.actions.wider")}
                          onClick={() => change(tile.id, (x) => ({ ...x, w: Math.min(12, x.w + 1) }))} />
                        <IconButton icon="chevron-up" label={t("insights.actions.lower")}
                          onClick={() => change(tile.id, (x) => ({ ...x, h: Math.max(2, x.h - 1) }))} />
                        <IconButton icon="chevron-down" label={t("insights.actions.taller")}
                          onClick={() => change(tile.id, (x) => ({ ...x, h: Math.min(12, x.h + 1) }))} />
                        <IconButton icon="settings" label={t("insights.actions.editTile")} onClick={() => setTileDialog(tile)} />
                        <IconButton icon="trash" label={t("insights.actions.removeTile")} onClick={() => change(tile.id, () => null)} />
                      </div>
                    )}
                  </header>
                  <div className="ins-tile-body">
                    {!r ? (
                      <Spinner inline />
                    ) : isError(r) ? (
                      <p className="ins-nodata">
                        {t("insights.failed")}: {r.message}
                      </p>
                    ) : (
                      <ChartView chart={tile.chart} result={r} height={height} onPick={pick(tile)} />
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>
      {alertsOpen && <AlertsDialog system={byKey.get("systeem")} onClose={() => setAlertsOpen(false)} />}
      {tileDialog && (
        <TileEditor
          tile={tileDialog === "new" ? null : tileDialog}
          sources={sources}
          onClose={() => setTileDialog(null)}
          onSave={(tile) => {
            setTileDialog(null);
            if (tileDialog === "new") setDraft((d) => relayout([...ordered(d), { ...tile, y: d.length }]));
            else change(tile.id, () => tile);
          }}
        />
      )}
    </Root>
  );
}
