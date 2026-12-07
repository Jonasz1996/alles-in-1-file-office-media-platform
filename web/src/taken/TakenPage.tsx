// /taken (plugin taken, docs/taken.md): de vervanger van Microsoft To Do. Links de slimme lijsten
// (Mijn dag, Belangrijk, Gepland, Aan mij toegewezen, Alle, Voltooid, Taken) en je eigen en
// gedeelde lijsten, in het midden de taken, rechts de details van de gekozen taak (Detail.tsx).
// Adressen: /taken/mijn-dag, /taken/<lijst-id>, met ?taak=<id> voor het detailvenster (een
// melding linkt naar /taken/<lijst-id>/<taak-id>; dat wordt hetzelfde).

import { type DragEvent, type FormEvent, type JSX, type KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { leaveShared } from "../agenda/api";
import { useReloadOn } from "../events";
import { errorText, t } from "../i18n";
import { bcp47 } from "../i18n/locale";
import { Link } from "../links";
import { navigate, type RouteProps, useQueryParam } from "../router";
import { Button, IconButton } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { useScope, useShortcuts } from "../ui/keys";
import { MenuButton, type MenuItem, useContextMenu } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as A from "./api";
import { type Actions, Detail } from "./Detail";
import { ImportDialog, SettingsDialog, ShareDialog, SuggestionsDialog } from "./Dialogs";
import { type TakenIconName, TIcon } from "./icons";
import {
  belongs,
  COLORS,
  dayLabel,
  dueState,
  exportName,
  groupPlanned,
  momentLabel,
  newTaskFor,
  parseDay,
  pathOf,
  reorder,
  type SmartView,
  sidebarGroups,
  smartViews,
  sortTasks,
  splitDone,
  viewKey,
  type Where,
  where,
  writableLists,
} from "./model";
import { Category, Check, Star } from "./parts";
import "./taken.css";

const SMART_ICON: Record<SmartView, { icon?: "sun" | "star" | "user" | "check"; own?: TakenIconName }> = {
  myday: { icon: "sun" },
  important: { icon: "star" },
  planned: { own: "calendar" },
  assigned: { icon: "user" },
  all: { own: "infinity" },
  completed: { icon: "check" },
};

type DialogState = null | "suggest" | "import" | "settings" | { share: A.TaskList };

const COLLAPSED_KEY = "taken.collapsed";

function readCollapsed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(COLLAPSED_KEY) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

export default function TakenPage({ params }: RouteProps): JSX.Element {
  const w = useMemo(() => where(params.view), [params.view]);
  const [taak, setTaak] = useQueryParam("taak");
  const [o, setO] = useState<A.Overview | null>(null);
  const [items, setItems] = useState<A.Task[] | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [extra, setExtra] = useState<A.Task | null>(null);
  const [missing, setMissing] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(readCollapsed);
  const [doneOpen, setDoneOpen] = useState(true);
  const addRef = useRef<HTMLInputElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);
  const inflight = useRef(0);
  const lastLoad = useRef(0);

  useScope("taken");

  // Een melding linkt naar /taken/<lijst>/<taak>: dat wordt /taken/<lijst>?taak=<taak>
  useEffect(() => {
    if (params.task) navigate(`${pathOf(w)}?taak=${encodeURIComponent(params.task)}`, { replace: true });
  }, [params.task, w]);

  useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 250);
    return () => clearTimeout(id);
  }, [q]);

  const load = useCallback(async () => {
    if (inflight.current > 0) return; // na de lopende wijziging laadt run() opnieuw
    const mine = ++seq.current;
    lastLoad.current = Date.now();
    const [ov, list] = await Promise.allSettled([A.overview(), A.tasks(query ? "all" : w.view, w.list, query)]);
    if (mine !== seq.current) return;
    if (ov.status === "fulfilled") {
      setO(ov.value);
      setPageError(null);
    } else setPageError(errorText(ov.reason));
    if (list.status === "fulfilled") {
      setItems(list.value);
      setListError(null);
    } else {
      setItems([]);
      setListError(errorText(list.reason));
    }
  }, [w.view, w.list, query]);

  useEffect(() => {
    setItems(null);
    setListError(null);
    void load();
  }, [load]);

  // Live: een wijziging door iemand met wie je de lijst deelt (of in een ander tabblad); niet
  // vlak na je eigen wijziging (die laadde al). Wat Tasks.org of Thunderbird via CalDAV doet,
  // komt binnen als je terugkomt naar het tabblad, of na twee minuten.
  useReloadOn((e) => e.type === "taken" && Date.now() - lastLoad.current > 1500, () => void load(), 400);
  useEffect(() => {
    const again = () => {
      if (!document.hidden) void load();
    };
    document.addEventListener("visibilitychange", again);
    const id = setInterval(again, 120_000);
    return () => {
      document.removeEventListener("visibilitychange", again);
      clearInterval(id);
    };
  }, [load]);

  const run = useCallback(
    async <T,>(work: () => Promise<T>): Promise<T | undefined> => {
      inflight.current++;
      try {
        return await work();
      } catch (e) {
        toast(errorText(e), { kind: "error" });
        return undefined;
      } finally {
        inflight.current--;
        if (inflight.current === 0) void load();
      }
    },
    [load],
  );

  const apply = useCallback(
    (task: A.Task) => {
      setItems((list) => {
        if (!list) return list;
        if (list.some((x) => x.id === task.id)) return list.map((x) => (x.id === task.id ? task : x));
        return o && !query && belongs(task, w, o.today, o.me.id, o.prefs.myday_due_today) ? [...list, task] : list;
      });
      setExtra((x) => (x && x.id === task.id ? task : x));
    },
    [o, query, w],
  );

  const drop = useCallback((id: string) => setItems((list) => list && list.filter((x) => x.id !== id)), []);

  // De gekozen taak: uit de lijst, of apart opgehaald (een melding naar een taak in een andere weergave)
  const current = taak ? (items?.find((x) => x.id === taak) ?? (extra?.id === taak ? extra : null)) : null;
  useEffect(() => {
    if (!taak || !items || items.some((x) => x.id === taak) || extra?.id === taak || missing === taak) return;
    let live = true;
    A.getTask(taak).then(
      (x) => live && setExtra(x),
      () => live && setMissing(taak),
    );
    return () => {
      live = false;
    };
  }, [taak, items, extra, missing]);

  const open = useCallback((id: string | null) => setTaak(id, { replace: true }), [setTaak]);

  const actions: Actions = useMemo(
    () => ({
      apply,
      run,
      patch: async (task, change) => {
        const out = await run(() => A.updateTask(task.id, change));
        if (out) apply(out);
        return out;
      },
      toggle(task, done) {
        apply({ ...task, done, completed_at: done ? new Date().toISOString() : null });
        void run(() => A.setDone(task.id, done)).then((r) => {
          if (!r) return;
          apply(r.task);
          if (r.next) {
            apply(r.next);
            const when = r.next.due && o ? dayLabel(r.next.due, o.today) : "";
            if (when) toast(t("taken.detail.next", { when }));
          }
        });
      },
      remove(task) {
        void (async () => {
          if (
            o?.prefs.confirm_delete &&
            !(await confirm({
              title: t("taken.detail.deleteTitle", { title: task.title }),
              message: t("taken.detail.deleteMessage"),
              confirm: t("taken.detail.delete"),
              danger: true,
            }))
          )
            return;
          const ok = await run(async () => {
            await A.deleteTask(task.id);
            return true;
          });
          if (!ok) return;
          drop(task.id);
          if (taak === task.id) open(null);
          toast(t("taken.detail.deleted", { title: task.title }));
        })();
      },
      move(task, listId) {
        void run(() => A.moveTask(task.id, listId)).then((moved) => {
          if (!moved) return;
          drop(task.id);
          apply(moved);
          if (taak === task.id) open(moved.id);
          toast(t("taken.detail.moved", { name: o?.lists.find((l) => l.id === listId)?.name ?? "" }));
        });
      },
      copy(task, listId) {
        void run(() => A.copyTask(task.id, listId)).then((copied) => {
          if (!copied) return;
          apply(copied);
          toast(t("taken.detail.copied", { name: o?.lists.find((l) => l.id === listId)?.name ?? "" }));
        });
      },
    }),
    [apply, run, drop, o, taak, open],
  );

  const list = w.view === "list" ? (o?.lists.find((l) => l.id === w.list) ?? null) : null;
  const key = viewKey(w);
  const sort: A.Sort = o?.prefs.sort[key] ?? "custom";
  const hideDone = o?.prefs.hide_done[key] ?? false;
  const canReorder = !query && w.view === "list" && sort === "custom" && !!list && list.permission !== "read";
  const categories = useMemo(() => [...new Set((items ?? []).flatMap((x) => x.categories))].sort(), [items]);

  async function newList() {
    const name = await prompt({ title: t("taken.lists.add"), label: t("taken.lists.name"), confirm: t("taken.lists.create") });
    if (!name?.trim()) return;
    const made = await run(() => A.createList(name.trim()));
    if (made) navigate(pathOf({ view: "list", list: made.id }));
  }

  async function savePrefs(change: Parameters<typeof A.editPrefs>[0]) {
    const prefs = await run(() => A.editPrefs(change));
    if (prefs) setO((cur) => cur && { ...cur, prefs });
  }

  async function dropOn(target: { list?: string; view?: SmartView }, e: DragEvent) {
    e.preventDefault();
    const id = e.dataTransfer.getData("application/x-taken") || dragging;
    setDragging(null);
    setDropAt(null);
    const task = items?.find((x) => x.id === id);
    if (!task || !o) return;
    if (target.list && target.list !== task.list_id) actions.move(task, target.list);
    else if (target.view === "myday" && !task.myday) await actions.patch(task, { myday: true });
    else if (target.view === "important" && !task.important) await actions.patch(task, { important: true });
    else if (target.view === "planned" && !task.due) await actions.patch(task, { due: o.today });
  }

  function reorderTo(id: string, before: string | null, ids: string[]) {
    if (!list || id === before) return;
    const next = reorder(ids, id, before);
    // Meteen zo tonen; de server zet X-APPLE-SORT-ORDER (zoals Tasks.org)
    setItems((cur) => cur && cur.map((x) => ({ ...x, order: next.includes(x.id) ? (next.indexOf(x.id) + 1) * 1000 : x.order })));
    void run(() => A.orderList(list.id, next));
  }

  const menu = useContextMenu<A.Task>((task) => taskMenu(task), t("taken.task.menu", { title: "" }).trim());

  function taskMenu(task: A.Task): MenuItem[] | null {
    if (!o) return null;
    const ro = !task.writable;
    const targets = writableLists(o).filter((l) => l.id !== task.list_id);
    const out: MenuItem[] = [
      {
        id: "myday",
        icon: "sun",
        label: task.myday ? t("taken.menu.removeMyDay") : t("taken.menu.addMyDay"),
        onSelect: () => void actions.patch(task, { myday: !task.myday }),
      },
    ];
    if (!ro) {
      out.push(
        {
          id: "important",
          icon: "star",
          label: task.important ? t("taken.menu.notImportant") : t("taken.menu.important"),
          onSelect: () => void actions.patch(task, { important: !task.important }),
        },
        {
          id: "done",
          icon: "check",
          label: task.done ? t("taken.menu.notDone") : t("taken.menu.done"),
          onSelect: () => actions.toggle(task, !task.done),
        },
        { id: "today", label: t("taken.menu.dueToday"), separatorBefore: true, onSelect: () => void actions.patch(task, { due: o.today }) },
        {
          id: "tomorrow",
          label: t("taken.menu.dueTomorrow"),
          onSelect: () => void actions.patch(task, { due: dayAfter(o.today) }),
        },
      );
      if (task.due) out.push({ id: "nodue", label: t("taken.menu.dueNone"), onSelect: () => void actions.patch(task, { due: null }) });
      if (targets.length) {
        out.push({
          id: "move",
          icon: "move",
          label: t("taken.menu.move"),
          separatorBefore: true,
          items: targets.map((l) => ({ id: l.id, label: l.name, onSelect: () => actions.move(task, l.id) })),
        });
      }
    }
    const copyTo = writableLists(o);
    if (copyTo.length) {
      out.push({
        id: "copy",
        icon: "copy",
        label: t("taken.menu.copy"),
        separatorBefore: ro,
        items: copyTo.map((l) => ({ id: l.id, label: l.name, onSelect: () => actions.copy(task, l.id) })),
      });
    }
    if (!ro) out.push({ id: "delete", icon: "trash", label: t("taken.menu.delete"), danger: true, separatorBefore: true, onSelect: () => actions.remove(task) });
    return out;
  }

  useShortcuts(
    [
      { combo: "n", label: t("taken.keys.add"), run: () => addRef.current?.focus(), when: () => !!addRef.current },
      { combo: "/", label: t("taken.keys.search"), run: () => searchRef.current?.focus() },
      { combo: "shift+n", label: t("taken.keys.list"), run: () => void newList() },
      { combo: "shift+d", label: t("taken.keys.myday"), run: () => navigate(pathOf({ view: "myday", list: null })) },
      { combo: "escape", run: () => open(null), when: () => !!taak },
    ],
    { scope: "taken", enabled: dialog === null },
  );

  if (pageError && !o) {
    return (
      <main className="wide taken-page">
        <PageTitle>{t("taken.title")}</PageTitle>
        <p className="field-error">{pageError}</p>
      </main>
    );
  }

  const shown = items ?? [];
  const title = query
    ? t("taken.results", { q: query })
    : w.view === "list"
      ? (list?.name ?? t("taken.title"))
      : t(`taken.views.${w.view}`);
  const base = o ? newTaskFor(w, o.today) : null;
  const canAdd = !query && !!o && base !== null && (w.view !== "list" || (!!list && list.permission !== "read"));

  return (
    <main className={taak ? "wide taken-page has-detail" : "wide taken-page"}>
      <PageTitle
        actions={
          <>
            <Button variant="ghost" onClick={() => setDialog("import")}>
              {t("taken.import.button")}
            </Button>{" "}
            <IconButton icon="settings" label={t("taken.settings.button")} onClick={() => setDialog("settings")} />
          </>
        }
      >
        {t("taken.title")}
      </PageTitle>
      {!o && <Spinner />}
      {o && (
        <div className="taken-box">
          <nav className="taken-side" aria-label={t("taken.lists.label")}>
            <input
              ref={searchRef}
              type="search"
              className="taken-search"
              aria-label={t("taken.search")}
              placeholder={t("taken.search")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setQ("");
              }}
            />
            <ul className="taken-nav">
              {smartViews(o, w.view).map((v) => (
                <SideItem
                  key={v}
                  to={pathOf({ view: v, list: null })}
                  current={!query && w.view === v}
                  label={t(`taken.views.${v}`)}
                  count={o.counts[v]}
                  icon={SMART_ICON[v].icon ? <Icon name={SMART_ICON[v].icon} /> : <TIcon name={SMART_ICON[v].own ?? "infinity"} />}
                  dropping={!!dragging && (v === "myday" || v === "important" || v === "planned")}
                  onDrop={(e) => void dropOn({ view: v }, e)}
                  onClick={() => setQ("")}
                />
              ))}
              {o.lists
                .filter((l) => l.is_default)
                .map((l) => (
                  <SideItem
                    key={l.id}
                    to={pathOf({ view: "list", list: l.id })}
                    current={!query && w.list === l.id}
                    label={l.name}
                    count={l.open}
                    icon={<TIcon name="home" />}
                    dropping={!!dragging}
                    onDrop={(e) => void dropOn({ list: l.id }, e)}
                    onClick={() => setQ("")}
                  />
                ))}
            </ul>
            <hr />
            {sidebarGroups(o).map(({ group, lists }) => {
              if (!group) {
                return (
                  <ul key="-" className="taken-nav">
                    {lists.map((l) => (
                      <ListItem key={l.id} l={l} current={!query && w.list === l.id} dragging={!!dragging} onDrop={(e) => void dropOn({ list: l.id }, e)} onClick={() => setQ("")} />
                    ))}
                  </ul>
                );
              }
              const closed = collapsed.has(group);
              return (
                <div key={group} className="taken-group">
                  <button
                    type="button"
                    className="taken-group-head"
                    aria-expanded={!closed}
                    aria-label={t("taken.lists.collapse", { name: group })}
                    onClick={() =>
                      setCollapsed((cur) => {
                        const next = new Set(cur);
                        if (next.has(group)) next.delete(group);
                        else next.add(group);
                        localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...next]));
                        return next;
                      })
                    }
                  >
                    <TIcon name="group" size={16} />
                    <span>{group}</span>
                    <Icon name={closed ? "chevron-right" : "chevron-down"} size={16} />
                  </button>
                  {!closed && (
                    <ul className="taken-nav">
                      {lists.map((l) => (
                        <ListItem key={l.id} l={l} current={!query && w.list === l.id} dragging={!!dragging} onDrop={(e) => void dropOn({ list: l.id }, e)} onClick={() => setQ("")} />
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
            <button type="button" className="taken-new-list" onClick={() => void newList()}>
              <TIcon name="plus" />
              <span>{t("taken.lists.add")}</span>
            </button>
          </nav>

          <section className="taken-main" aria-labelledby="taken-view-title">
            <header className="taken-head">
              <div className="taken-head-text">
                <h2 id="taken-view-title">
                  {list?.color && <span className="taken-dot" style={{ background: list.color }} aria-hidden="true" />}
                  {title}
                </h2>
                {!query && w.view === "myday" && <p className="muted">{longDay(o.today)}</p>}
                {list && list.permission !== "owner" && (
                  <p className="muted">
                    {t("taken.lists.sharedBy", { name: list.owner_name ?? "?" })}
                    {list.permission === "read" ? ` · ${t("taken.lists.readOnly")}` : ""}
                  </p>
                )}
              </div>
              <div className="taken-head-actions">
                {!query && w.view === "myday" && (
                  <Button variant="ghost" onClick={() => setDialog("suggest")}>
                    <TIcon name="bulb" /> {t("taken.suggest.button")}
                  </Button>
                )}
                {!query && w.view !== "planned" && w.view !== "completed" && (
                  <MenuButton
                    icon="sort-asc"
                    label={t("taken.sort.label")}
                    items={(["custom", "important", "due", "title", "created"] as const).map((s) => ({
                      id: s,
                      label: t(`taken.sort.${s}`),
                      checked: sort === s,
                      radio: true,
                      onSelect: () => void savePrefs({ view: key, sort: s }),
                    }))}
                  />
                )}
                {!query && (
                  <MenuButton
                    icon="more"
                    label={t("taken.list.menu")}
                    items={() => viewMenu({ o, list, w, hideDone, key, savePrefs, setDialog, run, onLeft: () => navigate(pathOf({ view: "myday", list: null })) })}
                  />
                )}
              </div>
            </header>
            {!query && sort !== "custom" && w.view !== "planned" && w.view !== "completed" && (
              <p className="taken-sorted muted">
                {t("taken.sort.by", { how: t(`taken.sort.${sort}`) })}{" "}
                <IconButton icon="close" label={t("taken.sort.custom")} onClick={() => void savePrefs({ view: key, sort: "custom" })} />
              </p>
            )}
            {list && list.permission === "read" && <p className="muted">{t("taken.readOnly")}</p>}

            {canAdd && base && (
              <AddBar
                inputRef={addRef}
                onAdd={async (text, due) => {
                  const made = await run(() => A.createTask({ ...base, title: text, due: due || base.due || null }));
                  if (made) apply(made);
                }}
              />
            )}

            {listError && (
              <p className="field-error">
                {listError} <Link to={pathOf({ view: "myday", list: null })}>{t("taken.views.myday")}</Link>
              </p>
            )}
            {items === null && <Spinner />}
            {items !== null && !listError && (
              <TaskSections
                tasks={shown}
                w={w}
                query={query}
                o={o}
                sort={sort}
                hideDone={hideDone}
                doneOpen={doneOpen}
                setDoneOpen={setDoneOpen}
                row={(task, ids) => (
                  <TaskRow
                    key={task.id}
                    task={task}
                    o={o}
                    w={w}
                    query={query}
                    selected={taak === task.id}
                    actions={actions}
                    onOpen={() => open(task.id)}
                    bind={menu.bind(task)}
                    draggable={task.writable && !query}
                    dropping={dropAt === task.id}
                    onDragStart={(e) => {
                      e.dataTransfer.setData("application/x-taken", task.id);
                      e.dataTransfer.setData("text/plain", task.title);
                      e.dataTransfer.effectAllowed = "copyMove";
                      setDragging(task.id);
                    }}
                    onDragEnd={() => {
                      setDragging(null);
                      setDropAt(null);
                    }}
                    onDragOver={(e) => {
                      if (!canReorder || !dragging || dragging === task.id || !ids.includes(dragging)) return;
                      e.preventDefault();
                      e.dataTransfer.dropEffect = "move";
                      setDropAt(task.id);
                    }}
                    onDrop={(e) => {
                      if (!canReorder || !dragging || !ids.includes(dragging)) return;
                      e.preventDefault();
                      const id = dragging;
                      setDragging(null);
                      setDropAt(null);
                      reorderTo(id, task.id, ids);
                    }}
                    onMove={
                      canReorder && ids.includes(task.id)
                        ? (by) => {
                            const i = ids.indexOf(task.id);
                            const j = i + by;
                            if (j < 0 || j >= ids.length) return;
                            reorderTo(task.id, by < 0 ? ids[j] : (ids[j + 1] ?? null), ids);
                          }
                        : undefined
                    }
                  />
                )}
              />
            )}
            {canReorder && !!dragging && (
              <div
                className="taken-drop-end"
                data-on={dropAt === "" || undefined}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDropAt("");
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const id = dragging;
                  setDragging(null);
                  setDropAt(null);
                  const open = sortTasks(shown.filter((x) => !x.done), "custom", { starredOnTop: false, newOnTop: o.prefs.new_on_top }).map((x) => x.id);
                  if (id) reorderTo(id, null, open);
                }}
              />
            )}
          </section>

          {taak && current && (
            <Detail key={current.id} task={current} o={o} categories={categories} actions={actions} onClose={() => open(null)} />
          )}
          {taak && !current && missing === taak && (
            <aside className="taken-detail" aria-label={t("taken.detail.label")}>
              <p className="muted">{t("taken.detail.notFound")}</p>
              <Button onClick={() => open(null)}>{t("taken.detail.close")}</Button>
            </aside>
          )}
        </div>
      )}
      {menu.element}
      {dialog === "suggest" && o && <SuggestionsDialog o={o} onClose={() => setDialog(null)} onAdded={apply} />}
      {dialog === "import" && o && <ImportDialog o={o} onClose={() => setDialog(null)} onDone={() => void load()} />}
      {dialog === "settings" && o && (
        <SettingsDialog prefs={o.prefs} onChange={(change) => void savePrefs(change)} onClose={() => setDialog(null)} />
      )}
      {dialog && typeof dialog === "object" && <ShareDialog list={dialog.share} onClose={() => setDialog(null)} />}
    </main>
  );
}

function dayAfter(day: string): string {
  const d = parseDay(day);
  d.setDate(d.getDate() + 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function longDay(day: string): string {
  return new Intl.DateTimeFormat(bcp47(), { weekday: "long", day: "numeric", month: "long" }).format(parseDay(day));
}

function SideItem({
  to,
  current,
  label,
  count,
  icon,
  color,
  sub,
  dropping,
  onDrop,
  onClick,
}: {
  to: string;
  current: boolean;
  label: string;
  count: number;
  icon: JSX.Element;
  color?: string | null;
  sub?: string;
  dropping: boolean;
  onDrop: (e: DragEvent) => void;
  onClick: () => void;
}): JSX.Element {
  const [over, setOver] = useState(false);
  return (
    <li>
      <Link
        to={to}
        className={current ? "current" : undefined}
        data-over={over || undefined}
        onClick={onClick}
        onDragOver={(e: DragEvent) => {
          if (!dropping) return;
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e: DragEvent) => {
          setOver(false);
          onDrop(e);
        }}
      >
        <span className="taken-side-icon" style={color ? { color } : undefined}>
          {icon}
        </span>
        <span className="taken-side-name">
          {label}
          {sub && <span className="muted taken-small">{sub}</span>}
        </span>
        {count > 0 && (
          <span className="taken-side-count" aria-label={t("taken.count", { n: count })}>
            {count}
          </span>
        )}
      </Link>
    </li>
  );
}

function ListItem({
  l,
  current,
  dragging,
  onDrop,
  onClick,
}: {
  l: A.TaskList;
  current: boolean;
  dragging: boolean;
  onDrop: (e: DragEvent) => void;
  onClick: () => void;
}): JSX.Element {
  return (
    <SideItem
      to={pathOf({ view: "list", list: l.id })}
      current={current}
      label={l.name}
      count={l.open}
      color={l.color}
      icon={<Icon name="list" />}
      sub={l.permission !== "owner" ? t("taken.lists.sharedBy", { name: l.owner_name ?? "?" }) : undefined}
      dropping={dragging && l.permission !== "read"}
      onDrop={onDrop}
      onClick={onClick}
    />
  );
}

/** Het menu "…" van een weergave: voor een lijst ook hernoemen, kleur, groep, delen, … */
function viewMenu({
  o,
  list,
  w,
  hideDone,
  key,
  savePrefs,
  setDialog,
  run,
  onLeft,
}: {
  o: A.Overview;
  list: A.TaskList | null;
  w: Where;
  hideDone: boolean;
  key: string;
  savePrefs: (change: Parameters<typeof A.editPrefs>[0]) => Promise<void>;
  setDialog: (d: DialogState) => void;
  run: Actions["run"];
  onLeft: () => void;
}): MenuItem[] {
  const out: MenuItem[] = [];
  if (list) {
    const owner = list.permission === "owner";
    if (owner) {
      out.push(
        {
          id: "rename",
          icon: "rename",
          label: t("taken.list.rename"),
          onSelect: () =>
            void prompt({ title: t("taken.list.rename"), label: t("taken.lists.name"), initial: list.name, confirm: t("taken.detail.save") }).then(
              (name) => name?.trim() && void run(() => A.editList(list.id, { name: name.trim() })),
            ),
        },
        {
          id: "color",
          label: t("taken.list.color"),
          items: (Object.keys(COLORS) as (keyof typeof COLORS)[]).map((c) => ({
            id: c,
            label: t(`taken.list.colors.${c}`),
            radio: true,
            checked: list.color?.toLowerCase() === COLORS[c],
            onSelect: () => void run(() => A.editList(list.id, { color: COLORS[c] })),
          })),
        },
      );
    }
    out.push({
      id: "group",
      label: t("taken.lists.toGroup"),
      items: [
        ...o.groups.map((g) => ({
          id: `g-${g}`,
          label: g,
          radio: true,
          checked: list.group === g,
          onSelect: () => void run(() => A.editList(list.id, { group: g })),
        })),
        {
          id: "new",
          label: t("taken.lists.newGroup"),
          separatorBefore: o.groups.length > 0,
          onSelect: () =>
            void prompt({ title: t("taken.lists.newGroup"), label: t("taken.lists.groupName"), confirm: t("taken.detail.save") }).then(
              (g) => g?.trim() && void run(() => A.editList(list.id, { group: g.trim() })),
            ),
        },
        ...(list.group ? [{ id: "none", label: t("taken.lists.noGroup"), onSelect: () => void run(() => A.editList(list.id, { group: null })) }] : []),
      ],
    });
    if (owner) out.push({ id: "share", icon: "share", label: t("taken.list.share"), onSelect: () => setDialog({ share: list }) });
    else {
      out.push({
        id: "leave",
        label: t("taken.list.leave"),
        onSelect: () =>
          void confirm({ title: t("taken.list.leaveTitle", { name: list.name }), message: t("taken.list.leaveMessage"), confirm: t("taken.list.leave") }).then(
            async (ok) => {
              if (!ok) return;
              const done = await run(async () => {
                await leaveShared(list.id);
                return true;
              });
              if (done) {
                toast(t("taken.list.left", { name: list.name }));
                onLeft();
              }
            },
          ),
      });
    }
    out.push({
      id: "duplicate",
      icon: "copy",
      label: t("taken.list.duplicate"),
      onSelect: () =>
        void run(() => A.duplicateList(list.id)).then((made) => {
          if (!made) return;
          toast(t("taken.list.duplicated", { name: made.name }));
          navigate(pathOf({ view: "list", list: made.id }));
        }),
    });
  }
  out.push({ id: "print", label: t("taken.list.print"), separatorBefore: out.length > 0, onSelect: () => window.print() });
  if (list) {
    out.push(
      {
        id: "json",
        icon: "download",
        label: t("taken.list.exportJson"),
        onSelect: () => void A.download(`${A.API}/lists/${list.id}/export.json`, exportName(list.name, "json")).catch((e) => toast(errorText(e), { kind: "error" })),
      },
      {
        id: "csv",
        icon: "download",
        label: t("taken.list.exportCsv"),
        onSelect: () => void A.download(`${A.API}/lists/${list.id}/export.csv`, exportName(list.name, "csv")).catch((e) => toast(errorText(e), { kind: "error" })),
      },
    );
  }
  if (w.view === "list" || w.view === "myday") {
    out.push({
      id: "done",
      label: hideDone ? t("taken.list.showDone") : t("taken.list.hideDone"),
      onSelect: () => void savePrefs({ view: key, hide_done: !hideDone }),
    });
  }
  if (list && list.permission === "owner") {
    out.push({
      id: "delete",
      icon: "trash",
      danger: true,
      separatorBefore: true,
      label: t("taken.list.delete"),
      disabled: list.is_default || list.calendar,
      reason: list.calendar ? t("taken.list.calendar") : undefined,
      onSelect: () =>
        void confirm({
          title: t("taken.list.deleteTitle", { name: list.name }),
          message: t("taken.list.deleteMessage"),
          confirm: t("taken.list.delete"),
          danger: true,
        }).then(async (ok) => {
          if (!ok) return;
          const done = await run(async () => {
            await A.deleteList(list.id);
            return true;
          });
          if (done) {
            toast(t("taken.list.deleted", { name: list.name }));
            onLeft();
          }
        }),
    });
  }
  return out;
}

function AddBar({ inputRef, onAdd }: { inputRef: React.RefObject<HTMLInputElement | null>; onAdd: (title: string, due: string) => Promise<void> }): JSX.Element {
  const [text, setText] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const title = text.replace(/\s+/g, " ").trim();
    if (!title || busy) return;
    setBusy(true);
    setText("");
    setDue("");
    try {
      await onAdd(title, due);
    } finally {
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  return (
    <form className="taken-add" onSubmit={(e) => void submit(e)}>
      <TIcon name="plus" />
      <input
        ref={inputRef}
        className="taken-add-input"
        aria-label={t("taken.add.label")}
        placeholder={t("taken.add.placeholder")}
        value={text}
        maxLength={300}
        onChange={(e) => setText(e.target.value)}
      />
      <input type="date" className="taken-add-due" aria-label={t("taken.add.due")} title={t("taken.add.due")} value={due} onChange={(e) => setDue(e.target.value)} />
      <Button type="submit" variant="primary" disabled={!text.trim()} busy={busy}>
        {t("taken.add.submit")}
      </Button>
    </form>
  );
}

function TaskSections({
  tasks,
  w,
  query,
  o,
  sort,
  hideDone,
  doneOpen,
  setDoneOpen,
  row,
}: {
  tasks: A.Task[];
  w: Where;
  query: string;
  o: A.Overview;
  sort: A.Sort;
  hideDone: boolean;
  doneOpen: boolean;
  setDoneOpen: (v: boolean) => void;
  row: (task: A.Task, ids: string[]) => JSX.Element;
}): JSX.Element {
  const opts = { starredOnTop: o.prefs.starred_on_top, newOnTop: o.prefs.new_on_top };
  if (tasks.length === 0) {
    return <p className="muted taken-empty">{query ? t("taken.noResults", { q: query }) : t(`taken.empty.${w.view}`)}</p>;
  }
  if (!query && w.view === "completed") {
    const { done } = splitDone(tasks);
    return <ul className="taken-list">{done.map((x) => row(x, []))}</ul>;
  }
  if (!query && w.view === "planned") {
    return (
      <>
        {groupPlanned(tasks, o.today).map((g) => (
          <details key={g.id} className="taken-section" open>
            <summary>
              {t(`taken.planned.${g.id}`)} <span className="muted">{g.tasks.length}</span>
            </summary>
            <ul className="taken-list">{g.tasks.map((x) => row(x, []))}</ul>
          </details>
        ))}
      </>
    );
  }
  const { open, done } = splitDone(tasks);
  const sorted = sortTasks(open, query ? "custom" : sort, opts);
  const ids = sorted.map((x) => x.id);
  return (
    <>
      {sorted.length > 0 ? <ul className="taken-list">{sorted.map((x) => row(x, ids))}</ul> : <p className="muted taken-empty">{t(`taken.empty.${query ? "all" : w.view}`)}</p>}
      {done.length > 0 && !(hideDone && !query) && (
        <details className="taken-section" open={doneOpen} onToggle={(e) => setDoneOpen((e.currentTarget as HTMLDetailsElement).open)}>
          <summary>{t("taken.task.done", { n: done.length })}</summary>
          <ul className="taken-list">{done.map((x) => row(x, []))}</ul>
        </details>
      )}
    </>
  );
}

function TaskRow({
  task,
  o,
  w,
  query,
  selected,
  actions,
  onOpen,
  bind,
  draggable,
  dropping,
  onDragStart,
  onDragEnd,
  onDragOver,
  onDrop,
  onMove,
}: {
  task: A.Task;
  o: A.Overview;
  w: Where;
  query: string;
  selected: boolean;
  actions: Actions;
  onOpen: () => void;
  bind: ReturnType<ReturnType<typeof useContextMenu<A.Task>>["bind"]>;
  draggable: boolean;
  dropping: boolean;
  onDragStart: (e: DragEvent) => void;
  onDragEnd: () => void;
  onDragOver: (e: DragEvent) => void;
  onDrop: (e: DragEvent) => void;
  onMove?: (by: -1 | 1) => void;
}): JSX.Element {
  const today = o.today;
  const due = dueState(task, today);
  const listName = o.lists.find((l) => l.id === task.list_id)?.name ?? "";
  const stepsDone = task.steps.filter((s) => s.done).length;
  const info: JSX.Element[] = [];
  if (query || w.view !== "list") info.push(<span key="list">{listName}</span>);
  if (task.myday && w.view !== "myday") {
    info.push(
      <span key="myday" className="taken-info">
        <Icon name="sun" size={16} /> {t("taken.task.myday")}
      </span>,
    );
  }
  if (task.steps.length) info.push(<span key="steps">{t("taken.task.steps", { done: stepsDone, total: task.steps.length })}</span>);
  if (task.due) {
    info.push(
      <span key="due" className="taken-info" data-due={due ?? undefined}>
        <TIcon name="calendar" size={16} /> {dayLabel(task.due, today)}
        {task.due_time ? ` ${task.due_time}` : ""}
      </span>,
    );
  }
  if (task.reminder && !task.done) {
    info.push(
      <span key="reminder" className="taken-info">
        <Icon name="bell" size={16} /> {momentLabel(task.reminder, today)}
      </span>,
    );
  }
  if (task.repeat) {
    info.push(
      <span key="repeat" className="taken-info" title={t("taken.task.repeats")}>
        <TIcon name="repeat" size={16} />
      </span>,
    );
  }
  if (task.note.trim()) {
    info.push(
      <span key="note" className="taken-info" title={t("taken.task.note")}>
        <TIcon name="note" size={16} />
      </span>,
    );
  }
  if (task.files.length) {
    info.push(
      <span key="files" className="taken-info" title={t("taken.task.files")}>
        <TIcon name="clip" size={16} />
      </span>,
    );
  }
  for (const c of task.categories) info.push(<Category key={`c-${c}`} name={c} />);

  function keys(e: KeyboardEvent<HTMLLIElement>) {
    bind.onKeyDown(e);
    if (e.defaultPrevented || !onMove || !e.altKey) return;
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      onMove(e.key === "ArrowUp" ? -1 : 1);
    }
  }

  return (
    <li
      className="taken-row"
      data-done={task.done || undefined}
      data-selected={selected || undefined}
      data-drop={dropping || undefined}
      draggable={draggable}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      onDragOver={onDragOver}
      onDrop={onDrop}
      {...bind}
      onKeyDown={keys}
    >
      <Check checked={task.done} label={t("taken.task.complete", { title: task.title })} disabled={!task.writable} onChange={(v) => actions.toggle(task, v)} />
      <button type="button" className="taken-row-main" aria-current={selected || undefined} aria-label={t("taken.task.open", { title: task.title })} onClick={onOpen}>
        <span className="taken-row-title">{task.title || t("taken.task.untitled")}</span>
        {info.length > 0 && (
          <span className="taken-row-info muted">
            {info.map((el, i) => (
              <span key={el.key ?? i} className="taken-row-part">
                {el}
              </span>
            ))}
          </span>
        )}
      </button>
      {task.assignee && (
        <span className="taken-avatar" title={t("taken.task.assigned", { name: task.assignee.name })}>
          {initialsOf(task.assignee.name)}
        </span>
      )}
      <Star on={task.important} label={t("taken.task.star", { title: task.title })} disabled={!task.writable} onChange={(v) => void actions.patch(task, { important: v })} />
    </li>
  );
}

function initialsOf(name: string): string {
  const words = name.trim().split(/[\s@._-]+/).filter(Boolean);
  return words
    .slice(0, 2)
    .map((x) => x[0]?.toUpperCase() ?? "")
    .join("");
}
