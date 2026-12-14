// Het detailvenster van een taak (rechts, zoals in To Do): titel, stappen, Mijn dag,
// herinnering, vervaldatum, herhalen, categorieën, toewijzen, bijlagen en de notitie. Alles
// wordt meteen bewaard (bij Enter of als je het veld verlaat).

import { type FormEvent, type JSX, useEffect, useRef, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuItem } from "../ui/Menu";
import { toast } from "../ui/toast";
import {
  addFile,
  addStep,
  deleteStep,
  editStep,
  members,
  openFile,
  orderSteps,
  type Overview,
  type Person,
  promoteStep,
  removeFile,
  type Task,
  type TaskChange,
} from "./api";
import { TIcon } from "./icons";
import {
  addDays,
  at9,
  DAYS,
  dayLabel,
  type Freq,
  laterToday,
  localInput,
  momentLabel,
  nextMonday,
  PRESETS,
  parseRule,
  repeatLabel,
  ruleText,
  shortDay,
  weekday,
  weekdayName,
  writableLists,
} from "./model";
import { Category, Check, Star } from "./parts";

/** Wat de pagina met een taak kan doen (één plek, voor de rijen, het contextmenu en hier). */
export interface Actions {
  patch(task: Task, change: TaskChange): Promise<Task | undefined>;
  toggle(task: Task, done: boolean): void;
  remove(task: Task): void;
  move(task: Task, listId: string): void;
  copy(task: Task, listId: string): void;
  apply(task: Task): void;
  run<T>(work: () => Promise<T>): Promise<T | undefined>;
}

export function Detail({
  task,
  o,
  categories,
  actions,
  onClose,
}: {
  task: Task;
  o: Overview;
  categories: string[];
  actions: Actions;
  onClose: () => void;
}): JSX.Element {
  const today = o.today;
  const ro = !task.writable;
  const listName = o.lists.find((l) => l.id === task.list_id)?.name ?? "";
  const [title, setTitle] = useState(task.title);
  const [note, setNote] = useState(task.note);
  const titleRef = useRef<HTMLTextAreaElement>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const [picking, setPicking] = useState<"due" | "reminder" | null>(null);
  const [repeatOpen, setRepeatOpen] = useState(false);
  const [people, setPeople] = useState<Person[]>([]);

  // Een ander (of hetzelfde, gewijzigd elders): de velden volgen, behalve het veld waarin je typt
  useEffect(() => {
    setTitle(task.title);
    setNote(task.note);
    setPicking(null);
  }, [task.id]);
  useEffect(() => {
    if (document.activeElement !== titleRef.current) setTitle(task.title);
  }, [task.title]);
  useEffect(() => {
    if (document.activeElement !== noteRef.current) setNote(task.note);
  }, [task.note]);

  useEffect(() => {
    let live = true;
    members(task.list_id).then(
      (p) => live && setPeople(p),
      () => live && setPeople([]),
    );
    return () => {
      live = false;
    };
  }, [task.list_id]);

  const patch = (change: TaskChange) => void actions.patch(task, change);

  function saveTitle() {
    const clean = title.replace(/\s+/g, " ").trim();
    if (!clean) setTitle(task.title);
    else if (clean !== task.title) patch({ title: clean });
  }

  function saveNote() {
    if (note !== task.note) patch({ note });
  }

  const now = new Date();
  const later = laterToday(now);
  const reminderItems: MenuItem[] = [
    ...(later ? [{ id: "later", label: `${t("taken.presets.laterToday")} (${fmt.time(later)})`, onSelect: () => patch({ reminder: later.toISOString() }) }] : []),
    {
      id: "tomorrow",
      label: `${t("taken.presets.tomorrow")} (${momentLabel(at9(addDays(today, 1)).toISOString(), today)})`,
      onSelect: () => patch({ reminder: at9(addDays(today, 1)).toISOString() }),
    },
    {
      id: "week",
      label: `${t("taken.presets.nextWeek")} (${momentLabel(at9(nextMonday(today)).toISOString(), today)})`,
      onSelect: () => patch({ reminder: at9(nextMonday(today)).toISOString() }),
    },
    { id: "pick", label: t("taken.presets.pickTime"), separatorBefore: true, onSelect: () => setPicking("reminder") },
  ];
  const dueItems: MenuItem[] = [
    { id: "today", label: `${t("taken.presets.today")} (${shortDay(today)})`, onSelect: () => patch({ due: today }) },
    {
      id: "tomorrow",
      label: `${t("taken.presets.tomorrow")} (${shortDay(addDays(today, 1))})`,
      onSelect: () => patch({ due: addDays(today, 1) }),
    },
    {
      id: "week",
      label: `${t("taken.presets.nextWeek")} (${shortDay(nextMonday(today))})`,
      onSelect: () => patch({ due: nextMonday(today) }),
    },
    { id: "pick", label: t("taken.presets.pick"), separatorBefore: true, onSelect: () => setPicking("due") },
  ];
  const repeatItems: MenuItem[] = [
    ...(Object.keys(PRESETS) as (keyof typeof PRESETS)[]).map((k) => ({
      id: k,
      label: t(`taken.repeat.${k}`),
      checked: task.repeat === PRESETS[k],
      radio: true,
      onSelect: () => patch({ repeat: PRESETS[k] }),
    })),
    { id: "custom", label: t("taken.repeat.custom"), separatorBefore: true, onSelect: () => setRepeatOpen(true) },
  ];
  const targets = writableLists(o).filter((l) => l.id !== task.list_id);
  const due = task.due;
  const overdue = !!due && !task.done && due < today;

  return (
    <aside className="taken-detail" aria-label={t("taken.detail.label")}>
      <div className="taken-detail-scroll">
        {ro && <p className="taken-note muted">{t("taken.readOnly")}</p>}
        <section className="taken-card">
          <div className="taken-detail-head">
            <Check checked={task.done} label={t("taken.task.complete", { title: task.title })} disabled={ro} onChange={(v) => actions.toggle(task, v)} />
            <textarea
              ref={titleRef}
              className="taken-title-input"
              aria-label={t("taken.detail.title")}
              value={title}
              rows={1}
              maxLength={300}
              readOnly={ro}
              data-done={task.done || undefined}
              onChange={(e) => setTitle(e.target.value.replace(/\n/g, " "))}
              onBlur={saveTitle}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  e.currentTarget.blur();
                } else if (e.key === "Escape") {
                  setTitle(task.title);
                }
              }}
            />
            <Star on={task.important} label={t("taken.task.star", { title: task.title })} disabled={ro} onChange={(v) => patch({ important: v })} />
          </div>
          <Steps task={task} ro={ro} actions={actions} />
        </section>

        <section className="taken-card">
          <button type="button" className="taken-prop" data-on={task.myday || undefined} disabled={ro} onClick={() => patch({ myday: !task.myday })}>
            <Icon name="sun" />
            <span>{task.myday ? t("taken.detail.inMyDay") : t("taken.detail.addMyDay")}</span>
          </button>
          {task.myday && !ro && <IconButton icon="close" label={t("taken.detail.removeMyDay")} onClick={() => patch({ myday: false })} />}
        </section>

        <section className="taken-card taken-props">
          <div className="taken-prop-row">
            <Prop ro={ro} on={!!task.reminder} items={reminderItems} label={t("taken.detail.remind")} icon={<Icon name="bell" />}>
              {task.reminder ? t("taken.detail.remindAt", { when: momentLabel(task.reminder, today) }) : t("taken.detail.remind")}
            </Prop>
            {task.reminder && !ro && <IconButton icon="close" label={t("taken.detail.removeReminder")} onClick={() => patch({ reminder: null })} />}
          </div>
          {picking === "reminder" && (
            <Picker
              kind="datetime-local"
              label={t("taken.detail.pickTime")}
              initial={task.reminder ? localInput(task.reminder) : `${addDays(today, 1)}T09:00`}
              onSave={(v) => {
                setPicking(null);
                patch({ reminder: new Date(v).toISOString() });
              }}
              onCancel={() => setPicking(null)}
            />
          )}

          <div className="taken-prop-row" data-late={overdue || undefined}>
            <Prop ro={ro} on={!!due} items={dueItems} label={t("taken.detail.due")} icon={<TIcon name="calendar" />}>
              {due
                ? `${t(overdue ? "taken.detail.dueWas" : "taken.detail.dueOn", { when: dayLabel(due, today) })}${task.due_time ? ` ${task.due_time}` : ""}`
                : t("taken.detail.due")}
            </Prop>
            {due && !ro && <IconButton icon="close" label={t("taken.detail.removeDue")} onClick={() => patch({ due: null })} />}
          </div>
          {picking === "due" && (
            <Picker
              kind="date"
              label={t("taken.detail.pick")}
              initial={due ?? today}
              onSave={(v) => {
                setPicking(null);
                patch({ due: v });
              }}
              onCancel={() => setPicking(null)}
            />
          )}

          <div className="taken-prop-row">
            <Prop ro={ro} on={!!task.repeat} items={repeatItems} label={t("taken.detail.repeat")} icon={<TIcon name="repeat" />}>
              {task.repeat ? repeatLabel(task.repeat) : t("taken.detail.repeat")}
            </Prop>
            {task.repeat && !ro && <IconButton icon="close" label={t("taken.detail.removeRepeat")} onClick={() => patch({ repeat: null })} />}
          </div>
        </section>

        <section className="taken-card">
          <Categories task={task} ro={ro} all={categories} onChange={(list) => patch({ categories: list })} />
        </section>

        {(people.length > 1 || task.assignee) && (
          <section className="taken-card">
            <label className="taken-prop-row taken-assign">
              <Icon name="user" />
              <span>{t("taken.detail.assign")}</span>
              <select
                value={task.assignee?.id ?? ""}
                disabled={ro}
                onChange={(e) => patch({ assignee: e.target.value || null })}
              >
                <option value="">{t("taken.detail.assignNone")}</option>
                {task.assignee && !people.some((p) => p.id === task.assignee?.id) && <option value={task.assignee.id}>{task.assignee.name}</option>}
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id === o.me.id ? t("taken.detail.me", { name: p.name }) : p.name}
                  </option>
                ))}
              </select>
            </label>
          </section>
        )}

        <section className="taken-card">
          <Files task={task} ro={ro} actions={actions} />
        </section>

        <section className="taken-card">
          <textarea
            ref={noteRef}
            className="taken-note-input"
            aria-label={t("taken.task.note")}
            placeholder={t("taken.detail.note")}
            value={note}
            rows={4}
            maxLength={20000}
            readOnly={ro}
            onChange={(e) => setNote(e.target.value)}
            onBlur={saveNote}
          />
        </section>
      </div>

      <footer className="taken-detail-foot">
        <IconButton icon="chevron-right" label={t("taken.detail.close")} onClick={onClose} />
        <span className="muted taken-small">
          {task.done && task.completed_at
            ? t("taken.detail.completedOn", { when: fmt.dateTime(task.completed_at) })
            : task.created_at
              ? t("taken.detail.created", { when: fmt.date(task.created_at) })
              : t("taken.detail.inList", { name: listName })}
        </span>
        {!ro && targets.length > 0 && (
          <MenuButton
            icon="move"
            label={t("taken.detail.move")}
            items={targets.map((l) => ({ id: l.id, label: l.name, onSelect: () => actions.move(task, l.id) }))}
          />
        )}
        {writableLists(o).length > 0 && (
          <MenuButton
            icon="copy"
            label={t("taken.detail.copy")}
            items={writableLists(o).map((l) => ({ id: l.id, label: l.name, onSelect: () => actions.copy(task, l.id) }))}
          />
        )}
        {!ro && <IconButton icon="trash" label={t("taken.detail.delete")} onClick={() => actions.remove(task)} />}
      </footer>

      {repeatOpen && (
        <RepeatDialog
          value={task.repeat}
          due={task.due ?? today}
          onClose={() => setRepeatOpen(false)}
          onSave={(rule) => {
            setRepeatOpen(false);
            patch({ repeat: rule });
          }}
        />
      )}
    </aside>
  );
}

/** Een eigenschap (herinnering, vervaldatum, herhalen): een knop met een menu, of alleen tekst. */
function Prop({
  ro,
  on,
  items,
  label,
  icon,
  children,
}: {
  ro: boolean;
  on: boolean;
  items: MenuItem[];
  label: string;
  icon: JSX.Element;
  children: string;
}): JSX.Element {
  if (ro) {
    return (
      <span className="taken-prop" data-on={on || undefined}>
        {icon}
        <span>{children}</span>
      </span>
    );
  }
  return (
    <MenuButton className={on ? "taken-prop is-on" : "taken-prop"} items={items} label={label}>
      {icon}
      <span>{children}</span>
    </MenuButton>
  );
}

function Picker({
  kind,
  label,
  initial,
  onSave,
  onCancel,
}: {
  kind: "date" | "datetime-local";
  label: string;
  initial: string;
  onSave: (v: string) => void;
  onCancel: () => void;
}): JSX.Element {
  const [value, setValue] = useState(initial);
  return (
    <form
      className="taken-picker"
      onSubmit={(e) => {
        e.preventDefault();
        if (value) onSave(value);
      }}
    >
      <input type={kind} aria-label={label} value={value} required autoFocus onChange={(e) => setValue(e.target.value)} />
      <Button type="submit" variant="primary" disabled={!value}>
        {t("taken.detail.save")}
      </Button>
      <Button variant="ghost" onClick={onCancel}>
        {t("taken.detail.cancel")}
      </Button>
    </form>
  );
}

function Steps({ task, ro, actions }: { task: Task; ro: boolean; actions: Actions }): JSX.Element {
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);

  async function add(e: FormEvent) {
    e.preventDefault();
    const title = text.trim();
    if (!title) return;
    setText("");
    const out = await actions.run(() => addStep(task.id, title));
    if (out) actions.apply(out);
    input.current?.focus();
  }

  function move(id: string, by: number) {
    const ids = task.steps.map((s) => s.id);
    const i = ids.indexOf(id);
    const j = i + by;
    if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    actions.apply({ ...task, steps: ids.map((x) => task.steps.find((s) => s.id === x)!) });
    void actions.run(() => orderSteps(task.id, ids)).then((out) => out && actions.apply(out));
  }

  return (
    <div className="taken-steps">
      {task.steps.length > 0 && (
        <ul aria-label={t("taken.detail.steps")}>
          {task.steps.map((s, i) => (
            <li key={s.id} data-done={s.done || undefined}>
              <Check
                small
                checked={s.done}
                label={t("taken.detail.stepDone", { title: s.title })}
                disabled={ro}
                onChange={(done) => {
                  actions.apply({ ...task, steps: task.steps.map((x) => (x.id === s.id ? { ...x, done } : x)) });
                  void actions.run(() => editStep(task.id, s.id, { done })).then((out) => out && actions.apply(out));
                }}
              />
              <StepTitle
                title={s.title}
                ro={ro}
                onSave={(title) => void actions.run(() => editStep(task.id, s.id, { title })).then((out) => out && actions.apply(out))}
              />
              {!ro && (
                <MenuButton
                  icon="more"
                  label={t("taken.detail.stepMenu", { title: s.title })}
                  items={[
                    { id: "up", label: t("taken.detail.stepUp"), disabled: i === 0, onSelect: () => move(s.id, -1) },
                    { id: "down", label: t("taken.detail.stepDown"), disabled: i === task.steps.length - 1, onSelect: () => move(s.id, 1) },
                    {
                      id: "promote",
                      label: t("taken.detail.promote"),
                      separatorBefore: true,
                      onSelect: () =>
                        void actions.run(() => promoteStep(task.id, s.id)).then((out) => {
                          if (!out) return;
                          actions.apply(out);
                          actions.apply({ ...task, steps: task.steps.filter((x) => x.id !== s.id) });
                          toast(t("taken.detail.promoted", { title: s.title }));
                        }),
                    },
                    {
                      id: "delete",
                      label: t("taken.detail.removeStep"),
                      danger: true,
                      onSelect: () => void actions.run(() => deleteStep(task.id, s.id)).then((out) => out && actions.apply(out)),
                    },
                  ]}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!ro && (
        <form className="taken-step-add" onSubmit={(e) => void add(e)}>
          <TIcon name="plus" />
          <input
            ref={input}
            value={text}
            maxLength={300}
            aria-label={t("taken.detail.addStepFirst")}
            placeholder={task.steps.length ? t("taken.detail.addStep") : t("taken.detail.addStepFirst")}
            onChange={(e) => setText(e.target.value)}
          />
        </form>
      )}
    </div>
  );
}

function StepTitle({ title, ro, onSave }: { title: string; ro: boolean; onSave: (title: string) => void }): JSX.Element {
  const [value, setValue] = useState(title);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (document.activeElement !== ref.current) setValue(title);
  }, [title]);
  return (
    <input
      ref={ref}
      className="taken-step-title"
      aria-label={t("taken.detail.stepTitle")}
      value={value}
      readOnly={ro}
      maxLength={300}
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => {
        const clean = value.trim();
        if (!clean) setValue(title);
        else if (clean !== title) onSave(clean);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        else if (e.key === "Escape") setValue(title);
      }}
    />
  );
}

function Categories({ task, ro, all, onChange }: { task: Task; ro: boolean; all: string[]; onChange: (list: string[]) => void }): JSX.Element {
  const [text, setText] = useState("");
  const listId = `taken-cats-${task.id}`;
  function add(e: FormEvent) {
    e.preventDefault();
    const names = text
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
    setText("");
    const next = [...task.categories];
    for (const n of names) if (!next.some((c) => c.toLowerCase() === n.toLowerCase())) next.push(n);
    if (next.length !== task.categories.length) onChange(next.slice(0, 20));
  }
  return (
    <div className="taken-cats">
      <div className="taken-prop-row">
        <Icon name="tag" />
        <span className="muted">{t("taken.detail.categories")}</span>
      </div>
      {task.categories.length > 0 && (
        <p className="taken-cat-list">
          {task.categories.map((c) => (
            <Category
              key={c}
              name={c}
              removeLabel={t("taken.detail.removeCategory", { name: c })}
              onRemove={ro ? undefined : () => onChange(task.categories.filter((x) => x !== c))}
            />
          ))}
        </p>
      )}
      {!ro && (
        <form className="taken-cat-add" onSubmit={add}>
          <input
            list={listId}
            value={text}
            maxLength={60}
            aria-label={t("taken.detail.addCategory")}
            placeholder={t("taken.detail.addCategory")}
            onChange={(e) => setText(e.target.value)}
          />
          <datalist id={listId}>
            {all
              .filter((c) => !task.categories.includes(c))
              .map((c) => (
                <option key={c} value={c} />
              ))}
          </datalist>
        </form>
      )}
    </div>
  );
}

function Files({ task, ro, actions }: { task: Task; ro: boolean; actions: Actions }): JSX.Element {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    try {
      for (const f of Array.from(files)) {
        const out = await actions.run(() => addFile(task.id, f));
        if (out) actions.apply(out);
      }
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="taken-files">
      {task.files.length > 0 && (
        <ul>
          {task.files.map((f) => (
            <li key={f.node_id ?? f.url ?? f.name}>
              <TIcon name="clip" size={16} />
              {f.node_id ? (
                <button type="button" className="link" onClick={() => void openFile(task, f).catch((e) => toast(errorText(e), { kind: "error" }))}>
                  {f.name}
                </button>
              ) : (
                <a href={f.url ?? "#"} target="_blank" rel="noopener noreferrer">
                  {f.name}
                </a>
              )}
              {f.node_id && !ro && (
                <IconButton
                  icon="close"
                  label={t("taken.detail.removeFile", { name: f.name })}
                  onClick={() => void actions.run(() => removeFile(task.id, f.node_id!)).then((out) => out && actions.apply(out))}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!ro && (
        <>
          <button type="button" className="taken-prop" disabled={busy} onClick={() => input.current?.click()} title={t("taken.detail.filesHint")}>
            <TIcon name="clip" />
            <span>{busy ? t("taken.detail.uploading") : t("taken.detail.file")}</span>
          </button>
          <input ref={input} type="file" multiple hidden onChange={(e) => void upload(e.target.files)} />
        </>
      )}
    </div>
  );
}

function RepeatDialog({
  value,
  due,
  onSave,
  onClose,
}: {
  value: string | null;
  due: string;
  onSave: (rule: string) => void;
  onClose: () => void;
}): JSX.Element {
  const start = parseRule(value);
  const [freq, setFreq] = useState<Freq>(start?.freq ?? "WEEKLY");
  const [interval, setEvery] = useState(start?.interval ?? 1);
  const [days, setDays] = useState<string[]>(start?.days.length ? start.days : [DAYS[weekday(due) - 1]]);
  const [count, setCount] = useState<number | null>(start?.count ?? null);

  function save() {
    onSave(
      ruleText({
        freq,
        interval: Math.max(1, Math.min(999, interval || 1)),
        days: freq === "WEEKLY" ? days : [],
        count: count && count > 0 ? count : null,
        until: count ? null : (start?.until ?? null),
        rest: freq === start?.freq ? start.rest : [],
      }),
    );
  }

  return (
    <Dialog
      title={t("taken.repeat.title")}
      size="s"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("taken.detail.cancel")}
          </Button>
          <Button variant="primary" onClick={save} disabled={freq === "WEEKLY" && days.length === 0}>
            {t("taken.detail.save")}
          </Button>
        </>
      }
    >
      <div className="taken-repeat">
        <label>
          {t("taken.repeat.interval")}
          <input type="number" min={1} max={999} value={interval} onChange={(e) => setEvery(Number(e.target.value))} />
        </label>
        <label>
          {t("taken.repeat.unit")}
          <select value={freq} onChange={(e) => setFreq(e.target.value as Freq)}>
            {(["DAILY", "WEEKLY", "MONTHLY", "YEARLY"] as const).map((f) => (
              <option key={f} value={f}>
                {t(`taken.repeat.units.${f}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {freq === "WEEKLY" && (
        <fieldset className="taken-days">
          <legend>{t("taken.repeat.days")}</legend>
          {DAYS.map((d) => (
            <label key={d} className="taken-day" data-on={days.includes(d) || undefined}>
              <input
                type="checkbox"
                checked={days.includes(d)}
                onChange={(e) => setDays((cur) => (e.target.checked ? [...cur, d] : cur.filter((x) => x !== d)))}
              />
              {weekdayName(d)}
            </label>
          ))}
        </fieldset>
      )}
      <fieldset className="taken-days">
        <legend>{t("taken.repeat.end")}</legend>
        <label>
          <input type="radio" name="end" checked={!count} onChange={() => setCount(null)} /> {t("taken.repeat.never")}
        </label>
        <label>
          <input type="radio" name="end" checked={!!count} onChange={() => setCount(count || 10)} /> {t("taken.repeat.after")}
        </label>
        {!!count && (
          <label>
            {t("taken.repeat.afterCount")}{" "}
            <input type="number" min={1} max={999} value={count} onChange={(e) => setCount(Number(e.target.value) || 1)} />
          </label>
        )}
      </fieldset>
      <p className="muted">
        {repeatLabel(
          ruleText({ freq, interval: Math.max(1, interval || 1), days: freq === "WEEKLY" ? days : [], count, until: null, rest: [] }),
        )}
      </p>
    </Dialog>
  );
}
