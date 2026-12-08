// /weer (plugin weer, docs/weer.md): het weer voor je standaardlocatie of een favoriet, uit de
// cache van de server. Nu, regen binnen het uur, waarschuwingen, per uur (48 u), 14 dagen, de
// radar (eigen chunk, pas bij openklappen), UV, luchtkwaliteit, pollen, maan, adviezen voor Thuis
// en je instellingen. Om de 5 minuten opnieuw uit de cache (nooit twee aanvragen tegelijk).
import { type JSX, lazy, Suspense, useEffect, useRef, useState } from "react";
import { usePolling } from "../admin/usePolling";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  type Advice,
  type Day,
  deg,
  type Forecast,
  getForecast,
  getPrefs,
  getThuis,
  type Hour,
  hhmm,
  type Loc,
  num,
  type Prefs,
  sameLoc,
  savePrefs,
  search,
  type Warning,
} from "./api";
import { WeatherIcon } from "./WeatherIcon";
import "./tile.css";
import "./weer.css";

const Radar = lazy(() => import("./Radar"));
const DAYS = ["zo", "ma", "di", "wo", "do", "vr", "za"];

function dayLabel(iso: string, i: number): string {
  if (i === 0) return t("weer.today");
  if (i === 1) return t("weer.tomorrow");
  const d = new Date(`${iso}T12:00:00`);
  return `${DAYS[d.getDay()]} ${d.getDate()}/${d.getMonth() + 1}`;
}

function updatedText(at: string | null | undefined): string {
  return at ? t("weer.updated", { time: fmt.time(at) }) : t("weer.never");
}

function WarningList({ items }: { items: Warning[] }): JSX.Element | null {
  if (items.length === 0) return null;
  return (
    <ul className="weer-warnings">
      {items.map((w, i) => (
        <li key={`${w.kind}-${w.onset}-${i}`} className={`weer-warning weer-${w.level}`}>
          <strong>
            {t(`weer.level.${w.level}`)} · {w.event || w.kind}
          </strong>
          {w.headline && <span> {w.headline}</span>}
          {(w.onset || w.expires) && (
            <span className="muted weer-small">
              {" "}
              ({w.onset ? fmt.dateTime(w.onset) : ""} → {w.expires ? fmt.dateTime(w.expires) : ""})
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Temperatuur als lijn, neerslag als staafjes, per uur. */
function HourChart({ hours }: { hours: Hour[] }): JSX.Element | null {
  if (hours.length < 2) return null;
  const w = 960;
  const h = 160;
  const step = w / hours.length;
  const temps = hours.map((x) => x.temp ?? 0);
  const lo = Math.floor(Math.min(...temps)) - 1;
  const hi = Math.ceil(Math.max(...temps)) + 1;
  const y = (v: number) => 20 + (h - 60) * (1 - (v - lo) / Math.max(1, hi - lo));
  const maxMm = Math.max(2, ...hours.map((x) => x.mm ?? 0));
  const line = hours.map((x, i) => `${i === 0 ? "M" : "L"}${(i + 0.5) * step} ${y(x.temp ?? 0).toFixed(1)}`).join(" ");
  return (
    <svg className="weer-chart" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={t("weer.hourly")}>
      {hours.map((x, i) => {
        const bar = ((x.mm ?? 0) / maxMm) * 40;
        return (
          <g key={x.time}>
            {bar > 0 && <rect x={i * step + 2} y={h - 20 - bar} width={step - 4} height={bar} className="weer-chart-rain" />}
            {i % 3 === 0 && (
              <>
                <text x={(i + 0.5) * step} y={h - 6} className="weer-chart-label">
                  {hhmm(x.time)}
                </text>
                <text x={(i + 0.5) * step} y={y(x.temp ?? 0) - 6} className="weer-chart-temp">
                  {deg(x.temp)}
                </text>
              </>
            )}
          </g>
        );
      })}
      <path d={line} className="weer-chart-line" />
    </svg>
  );
}

function Hours({ hours }: { hours: Hour[] }): JSX.Element {
  return (
    <div className="weer-hours" role="list">
      {hours.slice(0, 24).map((x) => (
        <div key={x.time} className="weer-hour" role="listitem">
          <span className="muted">{hhmm(x.time)}</span>
          <WeatherIcon icon={x.icon} size={24} label={x.text} />
          <strong>{deg(x.temp)}</strong>
          <span className="weer-small">{x.pop !== null ? `${num(x.pop)} %` : ""}</span>
          <span className="weer-small">{x.mm ? `${num(x.mm, 1)} mm` : ""}</span>
          <span className="weer-small muted">
            {num(x.wind)} {x.wind_dir}
          </span>
        </div>
      ))}
    </div>
  );
}

function Days({ days }: { days: Day[] }): JSX.Element {
  return (
    <table className="weer-days">
      <tbody>
        {days.map((d, i) => (
          <tr key={d.date}>
            <th scope="row">{dayLabel(d.date, i)}</th>
            <td>
              <WeatherIcon icon={d.icon} size={24} label={d.text} />
            </td>
            <td className="weer-days-text">{d.text}</td>
            <td>
              <span className="weer-min">{deg(d.min)}</span> / <strong>{deg(d.max)}</strong>
            </td>
            <td>
              {`${num(d.mm, 1)} mm${d.pop !== null ? ` · ${num(d.pop)} %` : ""}`}
            </td>
            <td>
              {`${num(d.wind)} km/h ${d.wind_dir}`}
              {d.gusts ? <span className="muted"> ({num(d.gusts)})</span> : null}
            </td>
            <td className="muted weer-small">
              ☀ {hhmm(d.sunrise)} – {hhmm(d.sunset)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Extras({ fc }: { fc: Forecast }): JSX.Element {
  const air = fc.air ?? {};
  const pollen = (["birch_pollen", "grass_pollen", "alder_pollen", "mugwort_pollen", "ragweed_pollen"] as const).filter(
    (k) => (air[k] ?? 0) > 0,
  );
  const today = fc.daily?.[0];
  return (
    <dl className="weer-extras">
      <div>
        <dt>{t("weer.uv")}</dt>
        <dd>
          {num(fc.current?.uv, 1)}
          {today?.uv !== undefined && today?.uv !== null && <span className="muted">{` (max ${num(today.uv, 1)})`}</span>}
        </dd>
      </div>
      <div>
        <dt>{t("weer.air")}</dt>
        <dd>
          {air.european_aqi !== undefined ? `${num(air.european_aqi)} · ${fc.air_text}` : "–"}
          {air.pm2_5 !== undefined && <span className="muted">{` · PM2,5 ${num(air.pm2_5, 1)}`}</span>}
        </dd>
      </div>
      <div>
        <dt>{t("weer.pollen")}</dt>
        <dd>{pollen.length ? pollen.map((k) => `${t(`weer.pollenKinds.${k}`)} ${num(air[k])}`).join(" · ") : t("weer.pollenNone")}</dd>
      </div>
      <div>
        <dt>{t("weer.moon")}</dt>
        <dd>
          {fc.moon.name} <span className="muted">({Math.round(fc.moon.lit * 100)} %)</span>
        </dd>
      </div>
      {today && (
        <div>
          <dt>{t("weer.sun")}</dt>
          <dd>
            {hhmm(today.sunrise)} – {hhmm(today.sunset)}
            {today.sun_hours !== null && <span className="muted"> · {t("weer.sunHours", { n: num(today.sun_hours, 1) })}</span>}
          </dd>
        </div>
      )}
    </dl>
  );
}

function Now({ fc }: { fc: Forecast }): JSX.Element | null {
  const c = fc.current;
  if (!c) return null;
  const facts: [string, string][] = [
    [t("weer.feels"), deg(c.feels)],
    [t("weer.wind"), `${num(c.wind)} km/h ${c.wind_dir}${c.wind_deg !== null ? ` (${num(c.wind_deg)}°)` : ""}`],
    [t("weer.gusts"), c.gusts !== null ? `${num(c.gusts)} km/h` : "–"],
    [t("weer.humidity"), c.humidity !== null ? `${num(c.humidity)} %` : "–"],
    [t("weer.pressure"), c.pressure !== null ? `${num(c.pressure)} hPa` : "–"],
    [t("weer.visibility"), c.visibility_km !== null ? `${num(c.visibility_km, 1)} km` : "–"],
    [t("weer.clouds"), c.clouds !== null ? `${num(c.clouds)} %` : "–"],
  ];
  return (
    <section className="weer-now">
      <div className="weer-now-main">
        <WeatherIcon icon={fc.icon} size={96} label={fc.text} />
        <div>
          <div className="weer-now-temp">{deg(c.temp)}</div>
          <div className="weer-now-text">{fc.text}</div>
          {fc.min !== undefined && (
            <div className="muted">
              {t("weer.minmax", { min: deg(fc.min), max: deg(fc.max) })}
            </div>
          )}
        </div>
      </div>
      <dl className="weer-facts">
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      {c.feels_text && <p className="muted weer-small">{c.feels_text}</p>}
    </section>
  );
}

function Search({ onPick }: { onPick(loc: Loc): void }): JSX.Element {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Loc[]>([]);
  const seq = useRef(0);
  useEffect(() => {
    const query = q.trim();
    if (query.length < 2) {
      setHits([]);
      return;
    }
    const mine = ++seq.current;
    const timer = window.setTimeout(() => {
      search(query).then(
        (r) => mine === seq.current && setHits(r),
        (e) => mine === seq.current && toast(errorText(e), { kind: "error" }),
      );
    }, 400);
    return () => window.clearTimeout(timer);
  }, [q]);
  return (
    <div className="weer-search">
      <input type="search" value={q} placeholder={t("weer.search")} aria-label={t("weer.search")} onChange={(e) => setQ(e.target.value)} />
      {hits.length > 0 && (
        <ul className="weer-hits" role="listbox">
          {hits.map((h) => (
            <li key={`${h.lat},${h.lon}`}>
              <button
                type="button"
                onClick={() => {
                  setQ("");
                  setHits([]);
                  onPick(h);
                }}
              >
                {h.name}
                <span className="muted">
                  {" "}
                  {[h.admin1, h.country].filter(Boolean).join(", ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Settings({ prefs, current, onSaved }: { prefs: Prefs; current: Loc; onSaved(p: Prefs): void }): JSX.Element {
  const [p, setP] = useState(prefs);
  const [busy, setBusy] = useState(false);
  useEffect(() => setP(prefs), [prefs]);
  const d = p.drempels;
  const setD = (k: keyof typeof d, v: number | boolean) => setP({ ...p, drempels: { ...d, [k]: v } });
  async function save(next: Prefs) {
    setBusy(true);
    try {
      const saved = await savePrefs(next);
      onSaved({ ...prefs, ...saved });
      toast(t("weer.saved"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  const rows: [keyof typeof d, keyof typeof d, string, string][] = [
    ["vorst", "vorst_grens", t("weer.th.frost"), "°C"],
    ["wind", "wind_grens", t("weer.th.wind"), "km/h"],
    ["regen", "regen_grens", t("weer.th.rain"), "mm / 3 u"],
    ["hitte", "hitte_grens", t("weer.th.heat"), "°C"],
  ];
  return (
    <form
      className="weer-settings stack"
      onSubmit={(e) => {
        e.preventDefault();
        void save(p);
      }}
    >
      <p>
        {t("weer.defaultIs", { name: p.default.name })}{" "}
        {!sameLoc(current, p.default) && (
          <Button onClick={() => void save({ ...p, default: current })} busy={busy}>
            {t("weer.makeDefault", { name: current.name })}
          </Button>
        )}
      </p>
      <label>
        {t("weer.province")}{" "}
        <select value={p.default.province} onChange={(e) => setP({ ...p, default: { ...p.default, province: e.target.value } })}>
          <option value="">–</option>
          {(prefs.provinces ?? []).map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </select>
      </label>
      <fieldset>
        <legend>{t("weer.thresholds")}</legend>
        {rows.map(([on, limit, label, unit]) => (
          <label key={on} className="weer-th">
            <input type="checkbox" checked={Boolean(d[on])} onChange={(e) => setD(on, e.target.checked)} /> {label}{" "}
            <input type="number" step="1" value={Number(d[limit])} onChange={(e) => setD(limit, Number(e.target.value))} aria-label={`${label} (${unit})`} /> {unit}
          </label>
        ))}
      </fieldset>
      <label>
        <input type="checkbox" checked={p.meldingen} onChange={(e) => setP({ ...p, meldingen: e.target.checked })} /> {t("weer.notify")}
      </label>
      <label>
        <input type="checkbox" checked={p.waarschuwingen} onChange={(e) => setP({ ...p, waarschuwingen: e.target.checked })} /> {t("weer.notifyWarnings")}
      </label>
      <label>
        <input type="checkbox" checked={p.ochtend} onChange={(e) => setP({ ...p, ochtend: e.target.checked })} /> {t("weer.morning")}{" "}
        <input type="number" min={4} max={11} value={p.ochtend_uur} onChange={(e) => setP({ ...p, ochtend_uur: Number(e.target.value) })} aria-label={t("weer.morningHour")} />
      </label>
      <label>
        <input type="checkbox" checked={p.thuis} onChange={(e) => setP({ ...p, thuis: e.target.checked })} /> {t("weer.thuisAdvice")}
      </label>
      {prefs.plugin_meldingen === false && <p className="muted">{t("weer.notifyOff")}</p>}
      <div>
        <Button type="submit" variant="primary" busy={busy}>
          {t("weer.save")}
        </Button>
      </div>
    </form>
  );
}

export default function WeerPage(_: RouteProps): JSX.Element {
  const plugins = usePlugins();
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  const [loc, setLoc] = useState<Loc | null>(null);
  const [fetchNow, setFetchNow] = useState(false);
  const [advice, setAdvice] = useState<Advice[]>([]);
  const [radarOpen, setRadarOpen] = useState(false);

  useEffect(() => {
    getPrefs().then(
      (p) => {
        setPrefs(p);
        setLoc(p.default);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);

  const { data: fc, error, reload } = usePolling(
    (signal) => (loc ? getForecast(loc, fetchNow, signal) : Promise.reject(new Error("geen locatie"))),
    5 * 60_000,
    { timeoutMs: 30_000 },
  );
  // Andere plek gekozen: meteen opnieuw (met ophalen als ze nog niet in de cache zit)
  useEffect(() => {
    if (loc) void reload();
  }, [loc, fetchNow]);
  useEffect(() => {
    if (!prefs || !plugins?.has("thuis")) return;
    getThuis(1).then((r) => setAdvice(r.advice), () => setAdvice([]));
  }, [prefs, plugins]);

  if (!prefs || !loc) {
    return (
      <main className="wide weer-page">
        <PageTitle>{t("weer.title")}</PageTitle>
        <Spinner />
      </main>
    );
  }
  const shown = fc && sameLoc(fc.location, loc) ? fc : null;
  const isFavorite = prefs.favorites.some((f) => sameLoc(f, loc)) || sameLoc(prefs.default, loc);
  const places = [prefs.default, ...prefs.favorites.filter((f) => !sameLoc(f, prefs.default))];

  async function toggleFavorite() {
    if (!prefs || !loc) return;
    const favorites = prefs.favorites.some((f) => sameLoc(f, loc)) ? prefs.favorites.filter((f) => !sameLoc(f, loc)) : [...prefs.favorites, loc];
    try {
      const saved = await savePrefs({ ...prefs, favorites });
      setPrefs({ ...prefs, ...saved });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <main className="wide weer-page">
      <PageTitle>{t("weer.title")}</PageTitle>
      <div className="weer-places">
        <select
          value={`${loc.lat},${loc.lon}`}
          aria-label={t("weer.place")}
          onChange={(e) => {
            const next = places.find((p) => `${p.lat},${p.lon}` === e.target.value);
            if (next) {
              setFetchNow(false);
              setLoc(next);
            }
          }}
        >
          {!places.some((p) => sameLoc(p, loc)) && <option value={`${loc.lat},${loc.lon}`}>{loc.name}</option>}
          {places.map((p) => (
            <option key={`${p.lat},${p.lon}`} value={`${p.lat},${p.lon}`}>
              {p.name}
            </option>
          ))}
        </select>
        <Search
          onPick={(l) => {
            setFetchNow(true);
            setLoc(l);
          }}
        />
        {!sameLoc(loc, prefs.default) && (
          <Button icon="star" onClick={() => void toggleFavorite()}>
            {isFavorite ? t("weer.unfavorite") : t("weer.favorite")}
          </Button>
        )}
      </div>

      {!shown ? (
        error ? <p className="muted">{errorText(error)}</p> : <Spinner />
      ) : !shown.available ? (
        <p className="muted">{t("weer.notYet")}</p>
      ) : (
        <>
          <WarningList items={shown.warnings} />
          {shown.rain && <p className="weer-rain">☂ {shown.rain}</p>}
          <Now fc={shown} />
          {advice.length > 0 && sameLoc(loc, prefs.default) && (
            <section>
              <h2>{t("weer.thuis")}</h2>
              <ul className="weer-advice">
                {advice.map((a) => (
                  <li key={a.soort}>
                    <Link to={a.link}>{a.text}</Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {shown.hourly && (
            <section>
              <h2>{t("weer.hourly")}</h2>
              <HourChart hours={shown.hourly} />
              <Hours hours={shown.hourly} />
            </section>
          )}
          {shown.daily && (
            <section>
              <h2>{t("weer.daily")}</h2>
              <Days days={shown.daily} />
            </section>
          )}
          {prefs.radar !== false && (
            <details className="weer-section" onToggle={(e) => setRadarOpen((e.target as HTMLDetailsElement).open)}>
              <summary>
                <h2>{t("weer.radar.title")}</h2>
              </summary>
              {radarOpen && (
                <Suspense fallback={<Spinner />}>
                  <Radar loc={loc} />
                </Suspense>
              )}
            </details>
          )}
          <section>
            <h2>{t("weer.extras")}</h2>
            <Extras fc={shown} />
          </section>
        </>
      )}
      <details className="weer-section">
        <summary>
          <h2>{t("weer.settings")}</h2>
        </summary>
        <Settings
          prefs={prefs}
          current={loc}
          onSaved={(p) => {
            setPrefs(p);
            if (sameLoc(p.default, loc)) setLoc(p.default);
          }}
        />
      </details>
      <footer className="weer-foot muted weer-small">
        {shown?.attribution || "Weerdata: Open-Meteo.com (CC BY 4.0)"} · {t("weer.warningsBy")} · {updatedText(shown?.updated)}
        {shown?.updated_warnings ? ` · ${t("weer.warningsUpdated", { time: fmt.time(shown.updated_warnings) })}` : ""}
      </footer>
    </main>
  );
}
