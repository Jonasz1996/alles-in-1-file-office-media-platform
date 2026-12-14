// /navigatie (plugin navigatie, docs/navigatie.md): een eigen gps. De kaart (MapLibre, vectortegels
// van het platform zelf, ook zonder internet), routes voor auto, fiets en te voet (Valhalla via de
// server), verkeersinfo op de kaart en langs je route, en een navigatiemodus die je positie volgt,
// de volgende stap toont en (als je wilt) uitspreekt. Een eigen chunk; MapLibre zelf ook (kaart.ts).
import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import type { RouteProps } from "../router";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { readTheme } from "../ui/theme";
import { toast } from "../ui/toast";
import {
  distance,
  duration,
  getInfo,
  getTraffic,
  type Info,
  type Melding,
  meters,
  nearestIndex,
  nextStep,
  type Place,
  type Profiel,
  planRoute,
  type Route,
  reverse,
  search,
} from "./api";
import type { KaartApi } from "./kaart";
import "./navigatie.css";

const PROFIELEN: Profiel[] = ["auto", "fiets", "voet"];
const TRAFFIC_EVERY_MS = 120_000;
const OFF_ROUTE_M = 60;

function isDark(): boolean {
  const th = readTheme();
  return th === "dark" || (th === "system" && !!window.matchMedia?.("(prefers-color-scheme: dark)").matches);
}

/** Een veld met zoeken (Nominatim via de server) en "Mijn locatie". */
function PlaceField({
  label,
  value,
  onPick,
  near,
}: {
  label: string;
  value: Place | null;
  onPick: (p: Place | null) => void;
  near: { lat: number; lon: number } | null;
}): JSX.Element {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Place[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => setQ(value ? value.name : ""), [value]);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 3 || (value && term === value.name)) {
      setHits([]);
      return;
    }
    const timer = window.setTimeout(() => {
      setBusy(true);
      search(term, near ?? undefined)
        .then(setHits, (e) => toast(errorText(e), { kind: "error" }))
        .finally(() => setBusy(false));
    }, 450);
    return () => window.clearTimeout(timer);
  }, [q, value, near]);

  function mine() {
    if (!navigator.geolocation) {
      toast(t("navigatie.noGps"), { kind: "error" });
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (p) => onPick({ name: t("navigatie.myLocation"), label: "", lat: p.coords.latitude, lon: p.coords.longitude }),
      () => toast(t("navigatie.noGps"), { kind: "error" }),
      { enableHighAccuracy: true, timeout: 15_000 },
    );
  }

  return (
    <div className="nav-field">
      <label>
        <span className="nav-field-label">{label}</span>
        <input type="search" value={q} placeholder={t("navigatie.searchPlaceholder")} onChange={(e) => setQ(e.target.value)} />
      </label>
      <Button icon="location" variant="ghost" onClick={mine} aria-label={t("navigatie.myLocation")} title={t("navigatie.myLocation")} />
      {busy && <Spinner inline />}
      {hits.length > 0 && (
        <ul className="nav-hits" role="listbox">
          {hits.map((h) => (
            <li key={`${h.lat},${h.lon}`}>
              <button
                type="button"
                onClick={() => {
                  setHits([]);
                  onPick(h);
                }}
              >
                <strong>{h.name}</strong> <span className="muted">{h.label}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function TrafficList({ items }: { items: Melding[] }): JSX.Element | null {
  if (items.length === 0) return null;
  return (
    <ul className="nav-traffic">
      {items.map((m) => (
        <li key={m.id} className={`nav-traffic-${m.soort}`}>
          <strong>{m.titel}</strong>
          {m.weg && <span> · {m.weg}</span>}
          {m.op_route_m != null && <span className="muted"> · {t("navigatie.after", { d: distance(m.op_route_m / 1000) })}</span>}
          {m.vertraging_s ? <span> · +{duration(m.vertraging_s)}</span> : null}
          {m.tekst && <div className="muted nav-small">{m.tekst}</div>}
        </li>
      ))}
    </ul>
  );
}

export default function NavigatiePage(_props: RouteProps): JSX.Element {
  const [info, setInfo] = useState<Info | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [from, setFrom] = useState<Place | null>(null);
  const [to, setTo] = useState<Place | null>(null);
  const [profiel, setProfiel] = useState<Profiel>("auto");
  const [routes, setRoutes] = useState<Route[]>([]);
  const [chosen, setChosen] = useState(0);
  const [busy, setBusy] = useState(false);
  const [showTraffic, setShowTraffic] = useState(true);
  const [avoid, setAvoid] = useState(true);
  const [driving, setDriving] = useState(false);
  const [speak, setSpeak] = useState(true);
  const [pos, setPos] = useState<[number, number] | null>(null);
  const [progress, setProgress] = useState(0);
  const holder = useRef<HTMLDivElement>(null);
  const map = useRef<KaartApi | null>(null);
  const spoken = useRef(-1);
  const offRoute = useRef(0);
  const fromRef = useRef<Place | null>(null);
  fromRef.current = from;
  const moveEnd = useRef<() => void>(() => undefined);

  useEffect(() => {
    getInfo().then(setInfo, (e) => setFailed(errorText(e)));
  }, []);

  // De kaart (pas als er een regio is)
  useEffect(() => {
    if (!info || !info.bounds || !holder.current) return;
    let alive = true;
    const el = holder.current;
    import("./kaart")
      .then(({ openMap }) =>
        openMap(el, info, {
      dark: isDark(),
      token: () => api.accessToken,
      onClick: (lon, lat) => {
        reverse(lat, lon).then(
          (p) => {
            if (!alive) return;
            if (fromRef.current) setTo(p);
            else setFrom(p);
          },
          (e) => toast(errorText(e), { kind: "error" }),
        );
      },
      onMoveEnd: () => moveEnd.current(),
        }),
      )
      .then(
      (m) => {
        if (alive) map.current = m;
        else m.remove();
      },
      (e) => setFailed(errorText(e)),
    );
    return () => {
      alive = false;
      map.current?.remove();
      map.current = null;
    };
  }, [info]);

  // Markers van vertrek en bestemming
  useEffect(() => {
    map.current?.setPoints(from, to);
  }, [from, to]);

  // Route(s) tekenen
  useEffect(() => {
    map.current?.setRoutes(routes, chosen);
  }, [routes, chosen]);

  // Verkeer in beeld, om de 2 minuten opnieuw
  const loadTraffic = useCallback(() => {
    const m = map.current;
    if (!m || !info?.traffic) return;
    if (!showTraffic) {
      m.setTraffic([]);
      return;
    }
    getTraffic(m.bbox()).then(
      (v) => map.current?.setTraffic(v.items),
      () => undefined,
    );
  }, [info, showTraffic]);
  useEffect(() => {
    if (!info?.traffic) return;
    moveEnd.current = loadTraffic;
    const first = window.setTimeout(loadTraffic, 1500);
    const timer = window.setInterval(loadTraffic, TRAFFIC_EVERY_MS);
    return () => {
      moveEnd.current = () => undefined;
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [info, loadTraffic]);

  const plan = useCallback(
    async (start: Place | null = from) => {
      if (!start || !to) return;
      setBusy(true);
      try {
        const r = await planRoute([start, to], profiel, avoid);
        setRoutes(r.routes);
        setChosen(0);
        setProgress(0);
        spoken.current = -1;
        if (r.vermeden > 0) toast(t("navigatie.avoided", { n: r.vermeden }));
        if (!driving) map.current?.fit(r.routes[0]?.lijn ?? []);
      } catch (e) {
        toast(errorText(e), { kind: "error" });
      } finally {
        setBusy(false);
      }
    },
    [from, to, profiel, avoid, driving],
  );

  // Navigeren: positie volgen, volgende stap, uitspreken, opnieuw rekenen als je afwijkt
  useEffect(() => {
    if (!driving || !navigator.geolocation) return;
    const id = navigator.geolocation.watchPosition(
      (p) => {
        const here: [number, number] = [p.coords.longitude, p.coords.latitude];
        setPos(here);
        map.current?.follow(here, p.coords.heading);
      },
      () => toast(t("navigatie.noGps"), { kind: "error" }),
      { enableHighAccuracy: true, maximumAge: 2000 },
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [driving]);

  const route = routes[chosen];
  useEffect(() => {
    if (!driving || !pos || !route) return;
    const near = nearestIndex(route.lijn, pos, progress);
    if (near.d > OFF_ROUTE_M) {
      offRoute.current += 1;
      if (offRoute.current === 3 && !busy) {
        offRoute.current = 0;
        void plan({ name: t("navigatie.myLocation"), label: "", lat: pos[1], lon: pos[0] });
      }
      return;
    }
    offRoute.current = 0;
    if (near.i !== progress) setProgress(near.i);
    const nxt = nextStep(route, near.i);
    if (speak && nxt.step && nxt.index !== spoken.current && nxt.meters < (profiel === "auto" ? 400 : 120)) {
      spoken.current = nxt.index;
      if ("speechSynthesis" in window) {
        const u = new SpeechSynthesisUtterance(nxt.step.spraak);
        u.lang = "nl-BE";
        window.speechSynthesis.speak(u);
      }
    }
  }, [driving, pos, route, progress, speak, profiel, busy, plan]);

  if (failed) return <p role="alert">{failed}</p>;
  if (!info) return <Spinner label={t("common.loading")} />;
  if (!info.bounds) {
    return (
      <div className="nav-empty">
        <PageTitle>{t("navigatie.title")}</PageTitle>
        <p>{t(info.admin ? "navigatie.noMapAdmin" : "navigatie.noMap")}</p>
        {info.admin && (
          <p>
            <a href="/beheer/plugins#plugin-navigatie">{t("navigatie.toAdmin")}</a>
          </p>
        )}
      </div>
    );
  }

  const next = driving && route ? nextStep(route, progress) : null;
  const left = route && driving && pos ? Math.max(0, route.km * 1000 - lineLength(route, progress)) : null;

  return (
    <div className={`nav-page${driving ? " nav-driving" : ""}`}>
      {!driving && <PageTitle>{t("navigatie.title")}</PageTitle>}
      <div className="nav-layout">
        <aside className="nav-panel" aria-label={t("navigatie.planner")}>
          {driving && next ? (
            <div className="nav-next" role="status" aria-live="polite">
              <div className="nav-next-dist">{distance(next.meters / 1000)}</div>
              <div className="nav-next-text">{next.step?.tekst ?? t("navigatie.arrived")}</div>
              {left != null && route && (
                <div className="muted">
                  {t("navigatie.remaining", { d: distance(left / 1000), time: duration((route.s * left) / Math.max(1, route.km * 1000)) })}
                </div>
              )}
              <div className="nav-row">
                <label>
                  <input type="checkbox" checked={speak} onChange={(e) => setSpeak(e.target.checked)} /> {t("navigatie.speak")}
                </label>
                <Button onClick={() => setDriving(false)}>{t("navigatie.stop")}</Button>
              </div>
            </div>
          ) : (
            <>
              <PlaceField label={t("navigatie.from")} value={from} onPick={setFrom} near={to} />
              <PlaceField label={t("navigatie.to")} value={to} onPick={setTo} near={from} />
              <div className="nav-row" role="group" aria-label={t("navigatie.mode")}>
                {PROFIELEN.map((p) => (
                  <Button key={p} variant={p === profiel ? "primary" : "default"} aria-pressed={p === profiel} onClick={() => setProfiel(p)}>
                    {t(`navigatie.profiel.${p}`)}
                  </Button>
                ))}
              </div>
              <div className="nav-row">
                {info.traffic && (
                  <label>
                    <input type="checkbox" checked={showTraffic} onChange={(e) => setShowTraffic(e.target.checked)} /> {t("navigatie.showTraffic")}
                  </label>
                )}
                {info.traffic && profiel === "auto" && (
                  <label>
                    <input type="checkbox" checked={avoid} onChange={(e) => setAvoid(e.target.checked)} /> {t("navigatie.avoidClosed")}
                  </label>
                )}
              </div>
              <div className="nav-row">
                <Button variant="primary" busy={busy} disabled={!from || !to || !info.routing} onClick={() => void plan()}>
                  {t("navigatie.plan")}
                </Button>
                {(from || to) && (
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setFrom(to);
                      setTo(from);
                      setRoutes([]);
                    }}
                  >
                    {t("navigatie.swap")}
                  </Button>
                )}
              </div>
              {!info.routing && <p className="muted">{t("navigatie.noRouting")}</p>}
              {!from && !to && <p className="muted nav-small">{t("navigatie.clickHint")}</p>}
              {routes.length > 0 && (
                <div className="nav-results">
                  {routes.map((r, i) => (
                    <button
                      key={`${r.km}-${r.s}-${i}`}
                      type="button"
                      className={`nav-route${i === chosen ? " nav-route-on" : ""}`}
                      aria-pressed={i === chosen}
                      onClick={() => setChosen(i)}
                    >
                      <strong>{duration(r.s + r.vertraging_s)}</strong> · {distance(r.km)}
                      {r.vertraging_s > 0 && <span className="nav-delay"> {t("navigatie.delay", { time: duration(r.vertraging_s) })}</span>}
                      {r.verkeer.length > 0 && <span className="muted"> · {t("navigatie.incidents", { n: r.verkeer.length })}</span>}
                    </button>
                  ))}
                  {route && (
                    <>
                      <Button
                        variant="primary"
                        onClick={() => {
                          setProgress(0);
                          spoken.current = -1;
                          setDriving(true);
                        }}
                      >
                        {t("navigatie.start")}
                      </Button>
                      <TrafficList items={route.verkeer} />
                      <ol className="nav-steps">
                        {route.stappen.map((s, i) => (
                          <li key={`${s.i}-${i}`}>
                            {s.tekst}
                            {s.km > 0 && <span className="muted"> · {distance(s.km)}</span>}
                          </li>
                        ))}
                      </ol>
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </aside>
        <div ref={holder} className="nav-map" />
      </div>
    </div>
  );
}

function lineLength(route: Route, upto: number): number {
  let m = 0;
  for (let i = 0; i < upto && i + 1 < route.lijn.length; i++) m += meters(route.lijn[i], route.lijn[i + 1]);
  return m;
}
