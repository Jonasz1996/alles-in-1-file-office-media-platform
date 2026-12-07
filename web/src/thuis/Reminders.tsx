// De herinneringen van Thuis: een lijst met Gedaan / Een week later / Weg, en een formulier voor
// een eigen herinnering (van een ding, of los op /thuis).

import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import { dateText, dueText, type Reminder, today } from "./api";

const R = "/api/v1/thuis/herinneringen";

export function ReminderList({
  items,
  onChanged,
  showAdd = true,
  itemId,
}: {
  items: Reminder[];
  onChanged: () => void;
  showAdd?: boolean;
  itemId?: string;
}): JSX.Element {
  const [adding, setAdding] = useState(false);
  async function act(path: string, body?: unknown, method = "POST") {
    try {
      await api.request(method, path, body);
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }
  return (
    <div className="thuis-reminders">
      {items.length === 0 && <p className="muted">{t("thuis.reminders.none")}</p>}
      <ul className="thuis-list">
        {items.map((r) => (
          <li key={r.id} className={r.days_left < 0 ? "late" : r.days_left <= 7 ? "soon" : undefined}>
            <span className="thuis-grow">
              <strong>{r.title}</strong>
              <span className="muted">
                {" "}
                · {dateText(r.due)} · {dueText(r)}
                {r.every ? ` · ↻ ${r.every} ${t(`thuis.reminders.unit.${r.unit}`)}` : ""}
              </span>
            </span>
            <Button onClick={() => void act(`${R}/${r.id}/gedaan`, {})}>{t("thuis.reminders.done")}</Button>{" "}
            <Button variant="ghost" onClick={() => void act(`${R}/${r.id}/uitstellen`, { days: 7 })}>
              {t("thuis.reminders.snooze")}
            </Button>{" "}
            {!r.key && (
              <Button variant="ghost" onClick={() => void act(`${R}/${r.id}`, undefined, "DELETE")}>
                {t("thuis.reminders.remove")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {showAdd &&
        (adding ? (
          <ReminderForm
            itemId={itemId}
            onDone={(saved) => {
              setAdding(false);
              if (saved) onChanged();
            }}
          />
        ) : (
          <Button icon="bell" onClick={() => setAdding(true)}>
            {t("thuis.reminders.add")}
          </Button>
        ))}
    </div>
  );
}

function ReminderForm({ itemId, onDone }: { itemId?: string; onDone: (saved: boolean) => void }): JSX.Element {
  const [title, setTitle] = useState("");
  const [due, setDue] = useState(today());
  const [every, setEvery] = useState("");
  const [unit, setUnit] = useState("month");
  const [lead, setLead] = useState("0");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.request("POST", R, {
        title,
        due,
        every: every ? Number(every) : null,
        unit,
        lead_days: Number(lead) || 0,
        item_id: itemId ?? null,
      });
      onDone(true);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="thuis-form" onSubmit={(e) => void submit(e)}>
      <Field label={t("thuis.reminders.what")}>{(p) => <input {...p} required value={title} onChange={(e) => setTitle(e.target.value)} data-autofocus />}</Field>
      <Field label={t("thuis.reminders.due")}>{(p) => <input {...p} type="date" required value={due} onChange={(e) => setDue(e.target.value)} />}</Field>
      <Field label={t("thuis.reminders.every")}>
        {(p) => (
          <span className="thuis-row">
            <input {...p} type="number" min={1} value={every} placeholder={t("thuis.reminders.once")} onChange={(e) => setEvery(e.target.value)} />
            <select aria-label={t("thuis.f.eenheid")} value={unit} onChange={(e) => setUnit(e.target.value)}>
              {(["day", "week", "month", "year"] as const).map((u) => (
                <option key={u} value={u}>
                  {t(`thuis.reminders.unit.${u}`)}
                </option>
              ))}
            </select>
          </span>
        )}
      </Field>
      <Field label={t("thuis.reminders.lead")}>{(p) => <input {...p} type="number" min={0} max={365} value={lead} onChange={(e) => setLead(e.target.value)} />}</Field>
      <div className="thuis-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("thuis.save")}
        </Button>{" "}
        <Button onClick={() => onDone(false)}>{t("thuis.cancel")}</Button>
      </div>
    </form>
  );
}
