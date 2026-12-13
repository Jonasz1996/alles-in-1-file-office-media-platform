// /sport/uitrusting: je uitrusting (schoenen, fiets, ...) met de kilometerteller, standaard per
// sport en een waarschuwing bij een grens (zoals FitTrackee en Strava). Ook de dialoog om de
// uitrusting van één activiteit te kiezen.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  addGear,
  deleteGear,
  GEAR_KINDS,
  type Gear,
  type GearKind,
  type GearRef,
  gearList,
  patchGear,
  SPORT_GROUPS,
  type SportGroup,
  type SportKind,
} from "./api";
import { duration, groupLabel, km, parseNumber, sportLabel } from "./format";
import { SportTabs } from "./SportTabs";
import "./sport.css";

export function gearKindLabel(k: GearKind): string {
  return t(`sport.gear.kinds.${k === "other" ? "misc" : k}`);
}

const kmText = (m: number | null): string => (m === null ? "" : String(Math.round(m / 1000)));

function GearDialog({ gear, onClose, onSaved }: { gear?: Gear; onClose(): void; onSaved(g: Gear): void }): JSX.Element {
  const [name, setName] = useState(gear?.name ?? "");
  const [kind, setKind] = useState<GearKind>(gear?.kind ?? "shoes");
  const [start, setStart] = useState(gear ? kmText(gear.start_distance) : "");
  const [alert, setAlert] = useState(gear ? kmText(gear.alert_distance) : "");
  const [sports, setSports] = useState<Set<SportKind>>(new Set(gear?.default_sports ?? []));
  const [notes, setNotes] = useState(gear?.notes ?? "");
  const [active, setActive] = useState(gear?.active ?? true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e?: FormEvent): Promise<void> {
    e?.preventDefault();
    if (!name.trim()) {
      setError(t("sport.gear.nameError"));
      return;
    }
    const lim = parseNumber(alert);
    const body = {
      name: name.trim(),
      kind,
      notes,
      active,
      start_distance: (parseNumber(start) ?? 0) * 1000,
      alert_distance: lim ? lim * 1000 : null,
      default_sports: [...sports],
    };
    setBusy(true);
    setError(null);
    try {
      onSaved(gear ? await patchGear(gear.id, body) : await addGear(body));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  function toggle(s: SportKind, on: boolean): void {
    setSports((cur) => {
      const next = new Set(cur);
      if (on) next.add(s);
      else next.delete(s);
      return next;
    });
  }

  return (
    <Dialog
      title={gear ? t("sport.gear.edit") : t("sport.gear.add")}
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
      <form className="stack" onSubmit={(e) => void save(e)}>
        <Field label={t("sport.gear.name")} error={error}>
          {(c) => <input {...c} data-autofocus type="text" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("sport.gear.kind")}>
          {(c) => (
            <select {...c} value={kind} onChange={(e) => setKind(e.target.value as GearKind)}>
              {GEAR_KINDS.map((k) => (
                <option key={k} value={k}>
                  {gearKindLabel(k)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="sport-manual-row">
          <Field label={t("sport.gear.start")} hint={t("sport.gear.startHint")}>
            {(c) => <input {...c} type="text" inputMode="decimal" value={start} onChange={(e) => setStart(e.target.value)} />}
          </Field>
          <Field label={t("sport.gear.alert")} hint={t("sport.gear.alertHint")}>
            {(c) => <input {...c} type="text" inputMode="decimal" value={alert} onChange={(e) => setAlert(e.target.value)} />}
          </Field>
        </div>
        <fieldset className="sport-gear-sports">
          <legend>{t("sport.gear.defaults")}</legend>
          <p className="muted">{t("sport.gear.defaultsHint")}</p>
          {(Object.keys(SPORT_GROUPS) as SportGroup[]).map((g) => (
            <div key={g}>
              <strong>{groupLabel(g)}</strong>
              <div className="sport-gear-checks">
                {SPORT_GROUPS[g].map((s) => (
                  <label key={s} className="sport-check">
                    <input type="checkbox" checked={sports.has(s)} onChange={(e) => toggle(s, e.target.checked)} />
                    <span>{sportLabel(s)}</span>
                  </label>
                ))}
              </div>
            </div>
          ))}
        </fieldset>
        <Field label={t("sport.detail.notes")}>
          {(c) => <textarea {...c} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}
        </Field>
        <label className="sport-check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          <span>{t("sport.gear.active")}</span>
        </label>
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

function GearCard({ g, onEdit, onDelete }: { g: Gear; onEdit(): void; onDelete(): void }): JSX.Element {
  const share = g.alert_distance ? Math.min(1, g.distance / g.alert_distance) : null;
  return (
    <li className={`sport-card sport-gear${g.active ? "" : " sport-gear-retired"}`}>
      <div className="sport-card-body">
        <div className="sport-gear-head">
          <strong className="sport-card-name">{g.name}</strong>
          <span className="muted">{gearKindLabel(g.kind)}</span>
          {!g.active && <span className="sport-badge">{t("sport.gear.retired")}</span>}
          {g.over && <span className="sport-badge sport-badge-warn">{t("sport.gear.replace")}</span>}
        </div>
        <dl className="sport-card-stats">
          <div>
            <dt>{t("sport.fields.distance")}</dt>
            <dd>{t("sport.units.km", { v: km(g.distance, 0) })}</dd>
          </div>
          <div>
            <dt>{t("sport.fields.moving")}</dt>
            <dd>{duration(g.moving)}</dd>
          </div>
          <div>
            <dt>{t("sport.gear.count")}</dt>
            <dd>{fmt.number(g.count)}</dd>
          </div>
          {g.last && (
            <div>
              <dt>{t("sport.gear.last")}</dt>
              <dd>{fmt.date(`${g.last}T12:00:00`)}</dd>
            </div>
          )}
        </dl>
        {share !== null && g.alert_distance !== null && (
          <div className="sport-gear-bar">
            <progress max={1} value={share} aria-label={t("sport.gear.alert")} />
            <span className="muted">{t("sport.gear.of", { km: km(g.alert_distance, 0) })}</span>
          </div>
        )}
        {g.default_sports.length > 0 && (
          <p className="muted">{t("sport.gear.defaultFor", { sports: fmt.list(g.default_sports.map(sportLabel)) })}</p>
        )}
        {g.notes && <p className="muted">{g.notes}</p>}
        <div className="sport-gear-actions">
          <Link to={`/sport?gear=${g.id}`}>{t("sport.gear.activities")}</Link>
          <Button icon="pen" onClick={onEdit}>
            {t("sport.gear.edit")}
          </Button>
          <Button icon="trash" variant="danger" onClick={onDelete}>
            {t("sport.detail.delete")}
          </Button>
        </div>
      </div>
    </li>
  );
}

export default function GearPage(): JSX.Element {
  const [items, setItems] = useState<Gear[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Gear | "new" | null>(null);

  function load(): void {
    gearList().then(setItems, (e) => setError(errorText(e)));
  }
  useEffect(load, []);

  async function remove(g: Gear): Promise<void> {
    const ok = await confirm({
      title: t("sport.detail.delete"),
      message: t("sport.gear.deleteConfirm", { name: g.name }),
      confirm: t("sport.detail.delete"),
      danger: true,
    });
    if (!ok) return;
    try {
      await deleteGear(g.id);
      load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <main className="wide sport-page">
      <PageTitle
        actions={
          <Button variant="primary" icon="pen" onClick={() => setEditing("new")}>
            {t("sport.gear.add")}
          </Button>
        }
      >
        {t("sport.gear.title")}
      </PageTitle>
      <SportTabs current="activities" />
      <p className="sport-back">
        <Link to="/sport">{t("sport.detail.back")}</Link>
      </p>
      <p className="muted sport-intro">{t("sport.gear.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {items === null && !error && <Spinner />}
      {items !== null && items.length === 0 && (
        <EmptyState
          icon="activity"
          title={t("sport.gear.empty")}
          action={
            <Button variant="primary" onClick={() => setEditing("new")}>
              {t("sport.gear.add")}
            </Button>
          }
        />
      )}
      {items && items.length > 0 && (
        <ul className="sport-list">
          {items.map((g) => (
            <GearCard key={g.id} g={g} onEdit={() => setEditing(g)} onDelete={() => void remove(g)} />
          ))}
        </ul>
      )}
      {editing && (
        <GearDialog
          gear={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </main>
  );
}

/** De uitrusting van één activiteit kiezen (vinkjes; uit dienst alleen als hij er al bij stond). */
export function PickGearDialog({
  current,
  onClose,
  onSave,
}: {
  current: readonly GearRef[];
  onClose(): void;
  onSave(ids: string[]): Promise<void>;
}): JSX.Element {
  const [items, setItems] = useState<Gear[] | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set(current.map((g) => g.id)));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    gearList().then(setItems, (e) => toast(errorText(e), { kind: "error" }));
  }, []);

  const shown = (items ?? []).filter((g) => g.active || chosen.has(g.id));
  return (
    <Dialog
      title={t("sport.gear.pick")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="primary"
            busy={busy}
            onClick={() => {
              setBusy(true);
              void onSave([...chosen]).finally(() => setBusy(false));
            }}
          >
            {t("sport.manual.save")}
          </Button>
        </>
      }
    >
      {items === null && <Spinner />}
      {items !== null && shown.length === 0 && (
        <p>
          {t("sport.gear.none")} <Link to="/sport/uitrusting">{t("sport.gear.title")}</Link>
        </p>
      )}
      <div className="stack">
        {shown.map((g) => (
          <label key={g.id} className="sport-check">
            <input
              type="checkbox"
              checked={chosen.has(g.id)}
              onChange={(e) =>
                setChosen((cur) => {
                  const next = new Set(cur);
                  if (e.target.checked) next.add(g.id);
                  else next.delete(g.id);
                  return next;
                })
              }
            />
            <span>
              {g.name} <span className="muted">· {gearKindLabel(g.kind)}</span>
            </span>
          </label>
        ))}
      </div>
    </Dialog>
  );
}
