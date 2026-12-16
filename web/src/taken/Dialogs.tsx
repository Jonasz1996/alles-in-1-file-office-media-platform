// De vensters van Taken: suggesties voor Mijn dag, overnemen uit Microsoft To Do (of een
// bestand), de instellingen en een lijst delen (dezelfde als bij Agenda → Verbinden).

import { type JSX, useEffect, useRef, useState } from "react";
import { ShareCalendar } from "../agenda/ShareCalendar";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  API,
  download,
  type ImportResult,
  importFile,
  type MsState,
  msPoll,
  msStart,
  msStop,
  type Overview,
  type Prefs,
  type Smart,
  type Suggestions,
  suggestions,
  type Task,
  type TaskList,
  updateTask,
} from "./api";
import { dayLabel, SMART_ORDER, writableLists } from "./model";

export function SuggestionsDialog({ o, onClose, onAdded }: { o: Overview; onClose: () => void; onAdded: (task: Task) => void }): JSX.Element {
  const [data, setData] = useState<Suggestions | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());

  useEffect(() => {
    suggestions().then(setData, (e) => toast(errorText(e), { kind: "error" }));
  }, []);

  async function add(task: Task) {
    try {
      const out = await updateTask(task.id, { myday: true });
      setAdded((s) => new Set(s).add(task.id));
      onAdded(out);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const sections = data
    ? (["earlier", "overdue", "today", "upcoming", "recent"] as const).map((k) => ({ k, tasks: data[k].filter((x) => !added.has(x.id)) })).filter((s) => s.tasks.length)
    : [];
  const listName = (id: string) => o.lists.find((l) => l.id === id)?.name ?? "";

  return (
    <Dialog title={t("taken.suggest.title")} onClose={onClose}>
      {!data && <Spinner />}
      {data && sections.length === 0 && <p className="muted">{t("taken.suggest.none")}</p>}
      {sections.map((s) => (
        <section key={s.k} className="taken-suggest">
          <h3>{t(`taken.suggest.${s.k}`)}</h3>
          <ul>
            {s.tasks.map((task) => (
              <li key={task.id}>
                <span className="taken-suggest-text">
                  <span>{task.title}</span>
                  <span className="muted taken-small">
                    {listName(task.list_id)}
                    {task.due ? ` · ${dayLabel(task.due, o.today)}` : ""}
                  </span>
                </span>
                <IconButton icon="sun" label={t("taken.suggest.add", { title: task.title })} onClick={() => void add(task)} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Dialog>
  );
}

export function ImportDialog({ o, onClose, onDone }: { o: Overview; onClose: () => void; onDone: () => void }): JSX.Element {
  const [ms, setMs] = useState<MsState | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // De stand van een lopende aanmelding (ook als je het venster opnieuw opent)
  useEffect(() => {
    msPoll().then(setMs, () => setMs(null));
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const state = ms?.state ?? "idle";
  useEffect(() => {
    if (state !== "waiting" && state !== "running") return;
    timer.current = setTimeout(
      () => {
        msPoll().then(
          (s) => {
            setMs(s);
            if (s.state === "done") onDone();
          },
          (e) => toast(errorText(e), { kind: "error" }),
        );
      },
      Math.max(2, ms?.interval ?? 5) * 1000,
    );
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [ms, state, onDone]);

  async function start() {
    setBusy(true);
    try {
      setMs(await msStart());
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    await msStop().catch(() => undefined);
    setMs(null);
  }

  async function pick(files: FileList | null) {
    const f = files?.[0];
    if (file.current) file.current.value = "";
    if (!f) return;
    setBusy(true);
    try {
      setResult(await importFile(await f.text(), f.name, target || null));
      onDone();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const done = ms?.state === "done" ? ms.result : null;
  const summary = (r: ImportResult) => (
    <p role="status">
      {t("taken.import.done", { lists: r.lists, tasks: r.tasks, updated: r.updated, steps: r.steps, files: r.files })}
      {r.skipped > 0 && ` ${t("taken.import.skipped", { n: r.skipped })}`}
    </p>
  );

  return (
    <Dialog
      title={t("taken.import.title")}
      onClose={onClose}
      actions={
        <Button variant="ghost" onClick={onClose}>
          {t("taken.import.close")}
        </Button>
      }
    >
      <p className="muted">{t("taken.import.intro")}</p>
      <section className="taken-import">
        <h3>{t("taken.import.msTitle")}</h3>
        <p className="muted">{t("taken.import.msIntro")}</p>
        {(state === "idle" || state === "error" || state === "done") && (
          <>
            {ms?.state === "error" && ms.error && (
              <p className="field-error">{errorText({ code: ms.error_code ?? undefined, message: ms.error })}</p>
            )}
            {done && summary(done)}
            <Button variant="primary" busy={busy} onClick={() => void start()}>
              {state === "idle" ? t("taken.import.msStart") : t("taken.import.again")}
            </Button>
          </>
        )}
        {state === "waiting" && ms?.user_code && (
          <div className="taken-code">
            <p>{t("taken.import.msCode", { url: ms.verification_uri ?? "https://microsoft.com/devicelogin" })}</p>
            <p>
              <code className="taken-code-value">{ms.user_code}</code>{" "}
              <Button
                variant="ghost"
                onClick={() =>
                  void navigator.clipboard?.writeText(ms.user_code ?? "").then(
                    () => toast(t("taken.import.msCopied")),
                    () => undefined,
                  )
                }
              >
                {t("taken.import.msCopy")}
              </Button>{" "}
              <a className="btn" href={ms.verification_uri ?? "https://microsoft.com/devicelogin"} target="_blank" rel="noopener noreferrer">
                {t("taken.import.msOpen")}
              </a>
            </p>
            <p className="muted" role="status">
              <Spinner /> {t("taken.import.msWaiting")}
            </p>
            <Button variant="ghost" onClick={() => void stop()}>
              {t("taken.import.msCancel")}
            </Button>
          </div>
        )}
        {state === "running" && (
          <p role="status">
            <Spinner />{" "}
            {t("taken.import.msRunning", {
              lists: ms?.progress?.lists ?? 0,
              tasks: ms?.progress?.tasks ?? 0,
              written: ms?.progress?.written ?? 0,
            })}
          </p>
        )}
      </section>
      <section className="taken-import">
        <h3>{t("taken.import.fileTitle")}</h3>
        <p className="muted">{t("taken.import.fileIntro")}</p>
        <label className="taken-import-target">
          {t("taken.import.target")}{" "}
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">{t("taken.import.targetAuto")}</option>
            {writableLists(o).map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </select>
        </label>{" "}
        <Button busy={busy} onClick={() => file.current?.click()}>
          {t("taken.import.file")}
        </Button>
        <input ref={file} type="file" hidden accept=".json,.csv,.ics,.txt,application/json,text/csv,text/calendar" onChange={(e) => void pick(e.target.files)} />
        {result && summary(result)}
      </section>
      <p>
        <Button variant="link" onClick={() => void download(`${API}/export.json`, "taken.json").catch((e) => toast(errorText(e), { kind: "error" }))}>
          {t("taken.import.exportAll")}
        </Button>
      </p>
    </Dialog>
  );
}

const PREF_KEYS = ["new_on_top", "starred_on_top", "myday_due_today", "confirm_delete"] as const;
const PREF_LABEL = {
  new_on_top: "taken.settings.newOnTop",
  starred_on_top: "taken.settings.starredOnTop",
  myday_due_today: "taken.settings.mydayDue",
  confirm_delete: "taken.settings.confirmDelete",
} as const;

export function SettingsDialog({
  prefs,
  onChange,
  onClose,
}: {
  prefs: Prefs;
  onChange: (change: Partial<Omit<Prefs, "sort" | "hide_done">>) => void;
  onClose: () => void;
}): JSX.Element {
  return (
    <Dialog
      title={t("taken.settings.title")}
      onClose={onClose}
      actions={
        <Button variant="primary" onClick={onClose}>
          {t("taken.settings.close")}
        </Button>
      }
    >
      <fieldset className="taken-settings">
        <legend>{t("taken.settings.general")}</legend>
        {PREF_KEYS.map((k) => (
          <label key={k} className="check">
            <input type="checkbox" checked={prefs[k]} onChange={(e) => onChange({ [k]: e.target.checked })} />
            {t(PREF_LABEL[k])}
          </label>
        ))}
      </fieldset>
      <fieldset className="taken-settings">
        <legend>{t("taken.settings.smart")}</legend>
        {SMART_ORDER.filter((v): v is Smart => v !== "myday").map((v) => (
          <label key={v} className="check">
            <input
              type="checkbox"
              checked={prefs.smart[v]}
              onChange={(e) => onChange({ smart: { ...prefs.smart, [v]: e.target.checked } })}
            />
            {t(`taken.views.${v}`)}
          </label>
        ))}
        <label className="check">
          <input type="checkbox" checked={prefs.hide_empty_smart} onChange={(e) => onChange({ hide_empty_smart: e.target.checked })} />
          {t("taken.settings.hideEmpty")}
        </label>
      </fieldset>
      <section className="taken-settings">
        <h3>{t("taken.settings.connect")}</h3>
        <p className="muted">{t("taken.settings.connectText")}</p>
        <Link to="/agenda">{t("taken.settings.connectLink")}</Link>
      </section>
    </Dialog>
  );
}

export function ShareDialog({ list, onClose }: { list: TaskList; onClose: () => void }): JSX.Element {
  return (
    <Dialog title={t("taken.list.shareTitle", { name: list.name })} onClose={onClose}>
      <p className="muted">{t("taken.list.shareHint")}</p>
      <ShareCalendar c={{ id: list.id, kind: "calendar", name: list.name, color: list.color, items: list.total, source_url: null }} onClose={onClose} />
    </Dialog>
  );
}
