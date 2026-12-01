// Taken op /agenda (BACKLOG punt 28): de VTODO's uit je agenda's, dezelfde als in Tasks.org
// (via DAVx⁵) of Thunderbird. Toevoegen (titel en eventueel een datum), afvinken, terugzetten en
// weggooien; de rest (herinneringen, prioriteit) wijzig je in de app.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { createTask, deleteTask, type Overview, overdue, setTaskDone, type Task, tasks, writable } from "./api";

function dueText(due: string): string {
  return due.length === 10 ? fmt.date(`${due}T12:00:00`) : fmt.dateTime(due);
}

export function TasksTab({ info }: { info: Overview | null }): JSX.Element {
  const [list, setList] = useState<Task[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const calendar = info ? (writable(info.calendars)[0]?.id ?? null) : null;

  async function reload() {
    try {
      setList(await tasks());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }

  useEffect(() => {
    void reload();
  }, []);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
      await reload();
    }
  }

  /** Meteen afgevinkt tonen (de server volgt); mislukt het, dan zet reload() het terug. */
  function toggle(task: Task, done: boolean) {
    setList((l) => l && l.map((x) => (x.id === task.id ? { ...x, done } : x)));
    void act(() => setTaskDone(task, done));
  }

  function add(e: FormEvent) {
    e.preventDefault();
    if (!calendar || !summary.trim()) return;
    void act(async () => {
      await createTask(calendar, summary.trim(), due || null);
      setSummary("");
      setDue("");
    });
  }

  return (
    <>
      {calendar && (
        <form className="agenda-task-new" onSubmit={add}>
          <input
            aria-label={t("agenda.tasks.title")}
            placeholder={t("agenda.tasks.placeholder")}
            value={summary}
            maxLength={300}
            onChange={(e) => setSummary(e.target.value)}
          />
          <input type="date" aria-label={t("agenda.tasks.due")} value={due} onChange={(e) => setDue(e.target.value)} />
          <Button type="submit" variant="primary" busy={busy} disabled={!summary.trim()}>
            {t("agenda.tasks.add")}
          </Button>
        </form>
      )}
      {error && <p className="field-error">{error}</p>}
      {!list && !error && <Spinner />}
      {list && list.length === 0 && <p className="muted">{t("agenda.tasks.empty")}</p>}
      {list && list.length > 0 && (
        <ul className="agenda-tasks">
          {list.map((task) => (
            <li key={task.id} data-done={task.done || undefined}>
              <label className="check">
                <input type="checkbox" checked={task.done} disabled={busy} onChange={(e) => toggle(task, e.target.checked)} />
                <span className={task.done ? "muted agenda-task-done" : undefined}>{task.summary || t("agenda.calendar.untitled")}</span>
              </label>
              {task.due && (
                <span className={overdue(task) ? "badge down" : "muted"}>
                  {overdue(task) ? t("agenda.tasks.late", { date: dueText(task.due) }) : dueText(task.due)}
                </span>
              )}
              <IconButton
                icon="trash"
                label={t("agenda.tasks.remove", { title: task.summary })}
                disabled={busy}
                onClick={() => void act(() => deleteTask(task))}
              />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
