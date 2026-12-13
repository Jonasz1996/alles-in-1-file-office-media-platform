// /thuis/verbruik (plugin thuis-verbruik, docs/thuis.md): de meters uit Home Assistant (P1: stroom
// afname/injectie, gas, water, vermogen) met hun verbruik per uur/dag/week/maand/jaar als staafjes,
// het totaal en de kost.

import { type FormEvent, type JSX, lazy, Suspense, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, loadAreas, type MessageKey, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { CHOICES, choiceLabel, money } from "./api";
import "./thuis.css";

// Weer naast het verbruik en de adviezen (plugin weer): een eigen chunk, alleen als hij aan staat
const WeerHistory = lazy(() => Promise.all([import("../weer/ThuisWeer"), loadAreas(["weer"])]).then(([m]) => ({ default: m.WeerHistory })));
const API = "/api/v1/thuis/verbruik";
type Period = "uur" | "dag" | "week" | "maand" | "jaar";
const RANGES = ["1", "7", "30", "90", "365", "1825"] as const;

interface Point {
  at: string;
  value: number;
  max?: number;
}
interface Meter {
  id: string;
  title: string;
  soort: string;
  eenheid: string;
  entity_id: string | null;
  tarief: number | null;
  kleur: string | null;
  now: number | null;
  now_at: string | null;
  total: number | null;
  cost: number | null;
  series: Point[];
}
interface Entity {
  entity_id: string;
  name: string;
  unit: string;
  device_class: string;
  state: string;
}

export default function VerbruikPage(): JSX.Element {
  const [period, setPeriod] = useState<Period>("dag");
  const [days, setDays] = useState<(typeof RANGES)[number]>("30");
  const plugins = usePlugins();
  const [meters, setMeters] = useState<Meter[] | null>(null);
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => {
    api.request<{ meters: Meter[] }>("GET", `${API}/overzicht?periode=${period}&dagen=${days}`).then(
      (r) => setMeters(r.meters),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [period, days]);
  useEffect(load, [load]);

  return (
    <main className="thuis-page wide">
      <PageTitle actions={<Button variant="primary" onClick={() => setAdding(true)}>{t("thuis.add.meter")}</Button>}>{t("thuis.sections.verbruik")}</PageTitle>
      <div className="thuis-row thuis-filters">
        <Field label={t("thuis.energy.period")}>
          {(p) => (
            <select {...p} value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
              {(["uur", "dag", "week", "maand", "jaar"] as const).map((x) => (
                <option key={x} value={x}>
                  {t(`thuis.energy.periods.${x}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("thuis.energy.days")}>
          {(p) => (
            <select {...p} value={days} onChange={(e) => setDays(e.target.value as (typeof RANGES)[number])}>
              {RANGES.map((x) => (
                <option key={x} value={x}>
                  {t(`thuis.energy.range.${x}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      {adding && (
        <MeterForm
          onDone={(saved) => {
            setAdding(false);
            if (saved) load();
          }}
        />
      )}
      {meters === null && <Spinner />}
      {meters?.length === 0 && !adding && (
        <EmptyState icon="list" title={t("thuis.sections.verbruik")} action={<Button onClick={() => setAdding(true)}>{t("thuis.add.meter")}</Button>}>
          {t("thuis.empty.meter")}
        </EmptyState>
      )}
      {meters?.map((m) => <MeterCard key={m.id} meter={m} onChanged={load} />)}
      {plugins?.has("weer") && (
        <Suspense fallback={null}>
          <WeerHistory days={Number(days)} />
        </Suspense>
      )}
    </main>
  );
}

function MeterCard({ meter, onChanged }: { meter: Meter; onChanged: () => void }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const counter = meter.soort !== "vermogen";
  const max = Math.max(0.0001, ...meter.series.map((p) => (counter ? p.value : (p.max ?? p.value))));
  async function act(path: string, body?: unknown) {
    setBusy(true);
    try {
      const r = await api.request<{ added?: number }>("POST", `${API}/meters/${meter.id}${path}`, body);
      if (r.added !== undefined) toast(t("thuis.energy.historyDone", { n: r.added }));
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!(await confirm({ title: t("thuis.remove"), message: t("thuis.removeText", { name: meter.title }), confirm: t("thuis.remove"), danger: true }))) return;
    await api.request("DELETE", `${API}/meters/${meter.id}`).catch((e) => toast(errorText(e), { kind: "error" }));
    onChanged();
  }
  return (
    <section className="thuis-meter">
      <header className="thuis-head">
        <h2>
          {meter.title} <span className="muted thuis-small">{choiceLabel("soort_meter", meter.soort)}</span>
        </h2>
        <span>
          <Button busy={busy} onClick={() => void act("/nu")}>
            {t("thuis.energy.readNow")}
          </Button>{" "}
          <Button busy={busy} variant="ghost" onClick={() => void act("/historiek", { dagen: 365 })}>
            {t("thuis.energy.history")}
          </Button>{" "}
          <Button variant="ghost" onClick={() => void remove()}>
            {t("thuis.remove")}
          </Button>
        </span>
      </header>
      <div className="thuis-tiles">
        {meter.now !== null && <div className="thuis-tile">{t("thuis.energy.now", { value: fmt.number(meter.now), unit: meter.eenheid })}</div>}
        {meter.total !== null && <div className="thuis-tile">{t("thuis.energy.total", { value: fmt.number(meter.total), unit: meter.eenheid })}</div>}
        {meter.cost !== null && <div className="thuis-tile">{t("thuis.energy.cost", { value: money(meter.cost) })}</div>}
      </div>
      {meter.series.length === 0 ? (
        <p className="muted">{t("thuis.energy.noData")}</p>
      ) : (
        <div className="thuis-chart" role="img" aria-label={meter.title}>
          {meter.series.map((p) => (
            <span
              key={p.at}
              className="thuis-col"
              style={{ height: `${(p.value / max) * 100}%`, background: meter.kleur ?? undefined }}
              title={`${p.at.slice(0, 16).replace("T", " ")}: ${fmt.number(p.value)} ${meter.eenheid}${p.max !== undefined ? ` (${t("thuis.energy.max")} ${fmt.number(p.max)})` : ""}`}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function MeterForm({ onDone }: { onDone: (saved: boolean) => void }): JSX.Element {
  const [entities, setEntities] = useState<Entity[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [entity, setEntity] = useState("");
  const [title, setTitle] = useState("");
  const [soort, setSoort] = useState("stroom_afname");
  const [tarief, setTarief] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.request<{ items: Entity[] }>("GET", `${API}/entiteiten`).then(
      (r) => setEntities(r.items),
      (e) => setError(errorText(e)),
    );
  }, []);
  function choose(id: string) {
    setEntity(id);
    const e = entities?.find((x) => x.entity_id === id);
    if (e) {
      if (!title) setTitle(e.name);
      setSoort(e.device_class === "power" ? "vermogen" : e.device_class === "gas" ? "gas" : e.device_class === "water" ? "water" : /export|injec|return|produc/i.test(e.entity_id) ? "stroom_injectie" : "stroom_afname");
    }
  }
  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setBusy(true);
    try {
      const e = entities?.find((x) => x.entity_id === entity);
      await api.request("POST", `${API}/meters`, {
        title: title || entity,
        data: { entity_id: entity, soort, eenheid: e?.unit ?? "", tarief: tarief || null },
      });
      onDone(true);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  if (error) return <p className="thuis-state expired">{t("thuis.energy.noHa")} ({error})</p>;
  if (!entities) return <Spinner />;
  return (
    <form className="thuis-form" onSubmit={(e) => void submit(e)}>
      <Field label={t("thuis.f.entity_id")}>
        {(p) => (
          <select {...p} required value={entity} onChange={(e) => choose(e.target.value)}>
            <option value="">{t("thuis.energy.pickSensor")}</option>
            {entities.map((e) => (
              <option key={e.entity_id} value={e.entity_id}>
                {e.name} ({e.entity_id}, {e.state} {e.unit})
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("thuis.name")}>{(p) => <input {...p} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
      <Field label={t("thuis.f.soort")}>
        {(p) => (
          <select {...p} value={soort} onChange={(e) => setSoort(e.target.value)}>
            {CHOICES.soort_meter.map((s) => (
              <option key={s} value={s}>
                {t(`thuis.choices.soort_meter.${s}` as MessageKey)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("thuis.f.tarief")}>{(p) => <input {...p} type="number" step="any" min={0} value={tarief} onChange={(e) => setTarief(e.target.value)} />}</Field>
      <div className="thuis-actions">
        <Button type="submit" variant="primary" busy={busy}>
          {t("thuis.save")}
        </Button>{" "}
        <Button onClick={() => onDone(false)}>{t("thuis.cancel")}</Button>
      </div>
    </form>
  );
}
