// Een afspraak maken, wijzigen of verwijderen op /agenda (BACKLOG punt 17). De server schrijft
// gewone iCalendar in dezelfde agenda, dus DAVx⁵ en Thunderbird zien het bij de volgende
// synchronisatie. Herhalingen en taken blijven in de app: die toont de dialoog alleen.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import {
  bodyOf,
  createEvent,
  type DavCollection,
  deleteEvent,
  type EventDetail,
  type EventForm,
  formOf,
  getEvent,
  newForm,
  updateEvent,
} from "./api";

export function EventDialog({
  eventId,
  day,
  calendars,
  onClose,
  onSaved,
}: {
  /** null: een nieuwe afspraak op `day` */
  eventId: string | null;
  day: string;
  calendars: DavCollection[];
  onClose: () => void;
  onSaved: () => void;
}): JSX.Element {
  const [detail, setDetail] = useState<EventDetail | null>(null);
  const [form, setForm] = useState<EventForm | null>(eventId ? null : newForm(calendars[0]?.id ?? "", day));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!eventId) return;
    let live = true;
    getEvent(eventId).then(
      (e) => {
        if (!live) return;
        setDetail(e);
        setForm(formOf(e));
      },
      (e: unknown) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [eventId]);

  const readOnly = detail !== null && !detail.editable;
  const set = (patch: Partial<EventForm>) => setForm((f) => (f ? { ...f, ...patch } : f));

  async function save(ev?: FormEvent) {
    ev?.preventDefault();
    if (!form || readOnly) return;
    const body = bodyOf(form);
    if (!body) {
      setError(t("agenda.edit.endBeforeStart"));
      return;
    }
    if (!body.summary) {
      setError(t("agenda.edit.titleNeeded"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (detail) await updateEvent(detail.id, body, detail.etag);
      else await createEvent(body);
      onSaved();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!detail) return;
    const ok = await confirm({
      title: t("agenda.edit.deleteTitle"),
      message: detail.summary ?? "",
      confirm: t("agenda.edit.delete"),
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteEvent(detail.id, detail.etag);
      onSaved();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  const title = eventId ? (readOnly ? t("agenda.edit.view") : t("agenda.edit.titleEdit")) : t("agenda.edit.titleNew");
  return (
    <Dialog
      title={title}
      onClose={onClose}
      actions={
        <>
          {detail && (
            <Button variant="danger" onClick={() => void remove()} disabled={busy}>
              {t("agenda.edit.delete")}
            </Button>
          )}
          <Button onClick={onClose}>{readOnly ? t("agenda.edit.close") : t("agenda.edit.cancel")}</Button>
          {!readOnly && (
            <Button variant="primary" busy={busy} disabled={!form} onClick={() => void save()}>
              {t("agenda.edit.save")}
            </Button>
          )}
        </>
      }
    >
      {!form && !error && <Spinner />}
      {readOnly && <p className="muted">{t("agenda.edit.inApp")}</p>}
      {form && (
        <form className="stack agenda-form" onSubmit={(e) => void save(e)}>
          <fieldset disabled={readOnly || busy}>
            <Field label={t("agenda.edit.summary")}>
              {(c) => (
                <input {...c} data-autofocus="" value={form.summary} maxLength={300} onChange={(e) => set({ summary: e.target.value })} />
              )}
            </Field>
            {calendars.length > 1 && !detail && (
              <Field label={t("agenda.edit.calendar")}>
                {(c) => (
                  <select {...c} value={form.calendar_id} onChange={(e) => set({ calendar_id: e.target.value })}>
                    {calendars.map((cal) => (
                      <option key={cal.id} value={cal.id}>
                        {cal.owner_name ? `${cal.name} (${cal.owner_name})` : cal.name}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            <label className="check">
              <input type="checkbox" checked={form.allDay} onChange={(e) => set({ allDay: e.target.checked })} />
              {t("agenda.calendar.allDay")}
            </label>
            <div className="agenda-when">
              <Field label={t("agenda.edit.start")}>
                {(c) => (
                  <input
                    {...c}
                    type="date"
                    value={form.startDate}
                    onChange={(e) =>
                      set({ startDate: e.target.value, endDate: form.endDate < e.target.value ? e.target.value : form.endDate })
                    }
                  />
                )}
              </Field>
              {!form.allDay && (
                <Field label={t("agenda.edit.startTime")}>
                  {(c) => <input {...c} type="time" value={form.startTime} onChange={(e) => set({ startTime: e.target.value })} />}
                </Field>
              )}
            </div>
            <div className="agenda-when">
              <Field label={t("agenda.edit.end")}>
                {(c) => <input {...c} type="date" value={form.endDate} onChange={(e) => set({ endDate: e.target.value })} />}
              </Field>
              {!form.allDay && (
                <Field label={t("agenda.edit.endTime")}>
                  {(c) => <input {...c} type="time" value={form.endTime} onChange={(e) => set({ endTime: e.target.value })} />}
                </Field>
              )}
            </div>
            <Field label={t("agenda.edit.location")}>
              {(c) => <input {...c} value={form.location} maxLength={300} onChange={(e) => set({ location: e.target.value })} />}
            </Field>
            <Field label={t("agenda.edit.description")}>
              {(c) => (
                <textarea {...c} rows={4} value={form.description} maxLength={4000} onChange={(e) => set({ description: e.target.value })} />
              )}
            </Field>
          </fieldset>
          {/* Enter in een veld bewaart */}
          <button type="submit" hidden />
        </form>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}
