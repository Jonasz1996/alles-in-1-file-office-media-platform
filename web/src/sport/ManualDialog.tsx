// Een activiteit zelf invoeren (zonder bestand: een zwembeurt, een match, een rit op de rollers),
// of de cijfers wijzigen van een activiteit zonder kaart. Ook de keuzelijst van de sporten, in
// groepen (lopen, fietsen, ...), die het overzicht en de activiteit gebruiken.

import { type FormEvent, type JSX, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import {
  type Activity,
  addActivity,
  type ManualIn,
  patchActivity,
  SPORT_GROUPS,
  type SportGroup,
  type SportKind,
} from "./api";
import { duration, groupLabel, parseDuration, parseNumber, sportLabel } from "./format";

export function SportOptions(): JSX.Element {
  return (
    <>
      {(Object.keys(SPORT_GROUPS) as SportGroup[]).map((g) => (
        <optgroup key={g} label={groupLabel(g)}>
          {SPORT_GROUPS[g].map((s) => (
            <option key={s} value={s}>
              {sportLabel(s)}
            </option>
          ))}
        </optgroup>
      ))}
    </>
  );
}

/** "2026-05-02T19:30" in de tijd van de browser (voor input type=datetime-local). */
function localInput(iso: string | null): string {
  const d = iso ? new Date(iso) : new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const num = (v: number | null | undefined, digits = 0): string =>
  v === null || v === undefined ? "" : String(Number(v.toFixed(digits))).replace(".", ",");

export function ManualDialog({
  activity,
  onClose,
  onSaved,
}: {
  /** Leeg: een nieuwe activiteit; anders de cijfers van deze activiteit zonder kaart wijzigen. */
  activity?: Activity;
  onClose(): void;
  onSaved(a: Activity): void;
}): JSX.Element {
  const a = activity;
  const [sport, setSport] = useState<SportKind>(a?.sport ?? "run");
  const [name, setName] = useState(a?.name ?? "");
  const [start, setStart] = useState(localInput(a?.start_at ?? null));
  const [time, setTime] = useState(a ? duration(a.elapsed) : "");
  const [moving, setMoving] = useState(a && a.moving !== a.elapsed ? duration(a.moving) : "");
  const [distance, setDistance] = useState(a ? num(a.distance / 1000, 2) : "");
  const [gain, setGain] = useState(a ? num(a.gain) : "");
  const [hr, setHr] = useState(a ? num(a.avg_hr) : "");
  const [calories, setCalories] = useState(a ? num(a.calories) : "");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [timeError, setTimeError] = useState<string | null>(null);

  async function save(e?: FormEvent): Promise<void> {
    e?.preventDefault();
    const elapsed = parseDuration(time);
    if (!elapsed) {
      setTimeError(t("sport.manual.timeError"));
      return;
    }
    setTimeError(null);
    const mov = moving.trim() ? parseDuration(moving) : null;
    const km = parseNumber(distance);
    const body: ManualIn = {
      sport,
      start_at: start,
      elapsed,
      moving: mov,
      distance: km === null ? 0 : km * 1000,
      gain: parseNumber(gain) ?? 0,
      avg_hr: parseNumber(hr),
      calories: parseNumber(calories),
    };
    setBusy(true);
    setError(null);
    try {
      if (a) {
        onSaved(await patchActivity(a.id, { ...body, name: name.trim() || a.name }));
      } else {
        onSaved(await addActivity({ ...body, name: name.trim() || null, notes }));
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={a ? t("sport.manual.editTitle") : t("sport.manual.title")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="primary" busy={busy} onClick={() => void save()}>
            {t("sport.manual.save")}
          </Button>
        </>
      }
    >
      <form className="stack sport-manual" onSubmit={(e) => void save(e)}>
        {!a && <p className="muted">{t("sport.manual.intro")}</p>}
        <Field label={t("sport.detail.sport")}>
          {(c) => (
            <select {...c} data-autofocus value={sport} onChange={(e) => setSport(e.target.value as SportKind)}>
              <SportOptions />
            </select>
          )}
        </Field>
        <Field label={t("sport.manual.name")} hint={a ? undefined : t("sport.manual.nameHint")}>
          {(c) => <input {...c} type="text" maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("sport.fields.start")}>
          {(c) => <input {...c} type="datetime-local" required value={start} onChange={(e) => setStart(e.target.value)} />}
        </Field>
        <div className="sport-manual-row">
          <Field label={t("sport.fields.elapsed")} hint={t("sport.manual.timeHint")} error={timeError}>
            {(c) => (
              <input {...c} type="text" inputMode="numeric" placeholder="1:00:00" value={time} onChange={(e) => setTime(e.target.value)} />
            )}
          </Field>
          <Field label={t("sport.fields.moving")} hint={t("sport.manual.movingHint")}>
            {(c) => <input {...c} type="text" inputMode="numeric" value={moving} onChange={(e) => setMoving(e.target.value)} />}
          </Field>
        </div>
        <div className="sport-manual-row">
          <Field label={t("sport.manual.distanceKm")}>
            {(c) => <input {...c} type="text" inputMode="decimal" value={distance} onChange={(e) => setDistance(e.target.value)} />}
          </Field>
          <Field label={t("sport.manual.gainM")}>
            {(c) => <input {...c} type="text" inputMode="numeric" value={gain} onChange={(e) => setGain(e.target.value)} />}
          </Field>
        </div>
        <div className="sport-manual-row">
          <Field label={t("sport.fields.hr")}>
            {(c) => <input {...c} type="text" inputMode="numeric" value={hr} onChange={(e) => setHr(e.target.value)} />}
          </Field>
          <Field label={t("sport.fields.calories")}>
            {(c) => <input {...c} type="text" inputMode="numeric" value={calories} onChange={(e) => setCalories(e.target.value)} />}
          </Field>
        </div>
        {!a && (
          <Field label={t("sport.detail.notes")}>
            {(c) => <textarea {...c} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />}
          </Field>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}
