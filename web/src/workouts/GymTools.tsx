// Hulpjes in de gym: de rusttimer (start vanzelf als je een set afvinkt; piept en trilt aan het
// einde) en de schijvencalculator (welke schijven per kant op de stang).

import { type JSX, useEffect, useState } from "react";
import { fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { beep, platesFor, type Profile } from "./meer";

export function RestTimer({ until, total, sound, onChange, onDone }: { until: number; total: number; sound: boolean; onChange(until: number): void; onDone(): void }): JSX.Element {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, []);
  const left = Math.max(0, Math.ceil((until - now) / 1000));
  useEffect(() => {
    if (left === 0) {
      beep(sound);
      onDone();
    }
  }, [left, sound, onDone]);
  const mm = Math.floor(left / 60);
  const ss = String(left % 60).padStart(2, "0");
  const pct = total > 0 ? Math.min(100, ((total - left) / total) * 100) : 100;
  return (
    <div className="wo-timer" role="timer" aria-live="off" aria-label={t("workouts.gym.rest")}>
      <div className="wo-timer-bar" style={{ width: `${pct}%` }} />
      <span className="wo-timer-label">{t("workouts.gym.rest")}</span>
      <strong className="wo-timer-time">
        {mm}:{ss}
      </strong>
      <Button onClick={() => onChange(until - 15_000)}>{t("workouts.gym.minus")}</Button>
      <Button onClick={() => onChange(until + 15_000)}>{t("workouts.gym.plus")}</Button>
      <Button variant="primary" onClick={onDone}>
        {t("workouts.gym.skip")}
      </Button>
    </div>
  );
}

export function PlateDialog({ weight, profile, onClose }: { weight: number | null; profile: Profile; onClose(): void }): JSX.Element {
  const [total, setTotal] = useState(weight ? String(weight) : "");
  const [bar, setBar] = useState(String(profile.bar_kg));
  const n = Number(total.replace(",", "."));
  const b = Number(bar.replace(",", "."));
  const ok = Number.isFinite(n) && Number.isFinite(b) && n > 0;
  const res = ok ? platesFor(n, b, profile.plates) : null;
  return (
    <Dialog title={t("workouts.gym.plates")} onClose={onClose} size="s">
      <div className="wo-form">
        <div className="wo-grid">
          <Field label={t("workouts.gym.total", { unit: profile.unit })}>
            {(c) => <input {...c} data-autofocus inputMode="decimal" value={total} onChange={(e) => setTotal(e.target.value)} />}
          </Field>
          <Field label={t("workouts.gym.bar", { unit: profile.unit })}>
            {(c) => <input {...c} inputMode="decimal" value={bar} onChange={(e) => setBar(e.target.value)} />}
          </Field>
        </div>
        {res && (
          <div role="status">
            <p>{res.per.length ? t("workouts.gym.perSide", { plates: res.per.map((p) => fmt.number(p)).join(" + ") }) : t("workouts.gym.barOnly")}</p>
            <div className="wo-plates" aria-hidden="true">
              {res.per.map((p, i) => (
                <span key={`${p}-${i}`} className="wo-plate" style={{ height: `${30 + Math.min(70, p * 2.6)}px` }}>
                  {fmt.number(p)}
                </span>
              ))}
            </div>
            {res.rest > 0 && <p className="muted">{t("workouts.gym.rest_left", { v: fmt.number(res.rest), unit: profile.unit })}</p>}
          </div>
        )}
        <div className="wo-actions">
          <Button variant="primary" onClick={onClose}>
            {t("workouts.close")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
