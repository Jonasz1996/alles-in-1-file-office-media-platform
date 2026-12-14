// De neerslagradar (plugin weer, RainViewer via de server): een eigen chunk, pas geladen als je de
// radar openklapt. Onder de radar de landsgrenzen van de eigen wereldkaart (/kaart/, geen tegels
// van buiten), in het midden de plek. De beelden laden één voor één (nooit een rij verbindingen
// tegelijk, Chromium heeft er maar 6 per site), daarna speelt de animatie (afgelopen ~2 uur).
import { type JSX, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { type Country, countryPaths, loadWorld } from "../photos/map/world";
import { latToY, lonToX } from "../photos/map/projection";
import { Button } from "../ui/Button";
import { Spinner } from "../ui/Spinner";
import { API, type Loc } from "./api";

interface Index {
  zoom: number;
  tile: number;
  size: number;
  frames: { time: number }[];
  updated: string | null;
  attribution: string;
}

const STEP_MS = 600;

function frameUrl(time: number, loc: Loc): string {
  return `${API}/radar/${time}.png?lat=${loc.lat.toFixed(2)}&lon=${loc.lon.toFixed(2)}`;
}

function clock(unix: number): string {
  return new Date(unix * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function Radar({ loc }: { loc: Loc }): JSX.Element {
  const [index, setIndex] = useState<Index | null>(null);
  const [error, setError] = useState("");
  const [world, setWorld] = useState<Country[] | null>(null);
  const [ready, setReady] = useState<Set<number>>(new Set());
  const [pos, setPos] = useState(0);
  const [playing, setPlaying] = useState(true);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    abort.current?.abort();
    abort.current = controller;
    setReady(new Set());
    setIndex(null);
    api
      .request<Index>("GET", `${API}/radar?lat=${loc.lat}&lon=${loc.lon}`, undefined, { signal: controller.signal })
      .then(async (idx) => {
        setIndex(idx);
        setPos(Math.max(0, idx.frames.length - 1));
        // Eén voor één, de nieuwste eerst (die zie je meteen)
        for (const f of [...idx.frames].reverse()) {
          if (controller.signal.aborted) return;
          await new Promise<void>((done) => {
            const img = new Image();
            img.onload = img.onerror = () => done();
            img.src = frameUrl(f.time, loc);
          });
          if (!controller.signal.aborted) setReady((r) => new Set(r).add(f.time));
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e));
      });
    loadWorld().then(setWorld, () => setWorld([]));
    return () => controller.abort();
  }, [loc]);

  const frames = index?.frames ?? [];
  const allReady = frames.length > 0 && frames.every((f) => ready.has(f.time));
  useEffect(() => {
    if (!playing || !allReady) return;
    const timer = window.setInterval(() => setPos((p) => (p + 1) % frames.length), STEP_MS);
    return () => window.clearInterval(timer);
  }, [playing, allReady, frames.length]);

  const size = index?.size ?? 512;
  const borders = useMemo(() => {
    if (!world || !index) return null;
    const scale = 2 ** index.zoom * (index.tile / 256);
    const cx = lonToX(loc.lon) * 256 * scale;
    const cy = latToY(loc.lat) * 256 * scale;
    const near = world.filter((c) => c.box[0] < loc.lon + 6 && c.box[2] > loc.lon - 6 && c.box[1] < loc.lat + 4 && c.box[3] > loc.lat - 4);
    const paths = countryPaths(world);
    return { transform: `translate(${size / 2 - cx} ${size / 2 - cy}) scale(${scale})`, paths: near.map((c) => paths[world.indexOf(c)]) };
  }, [world, index, loc, size]);

  if (error) return <p className="muted">{error}</p>;
  if (!index) return <Spinner />;
  if (frames.length === 0) return <p className="muted">{t("weer.radar.none")}</p>;
  const current = frames[Math.min(pos, frames.length - 1)];
  return (
    <div className="weer-radar">
      <div className="weer-radar-map" style={{ aspectRatio: "1 / 1" }}>
        <svg viewBox={`0 0 ${size} ${size}`} className="weer-radar-base" aria-hidden="true">
          <rect width={size} height={size} className="weer-radar-sea" />
          {borders && (
            <g transform={borders.transform}>
              {borders.paths.map((d, i) => (
                <path key={i} d={d} className="weer-radar-land" vectorEffect="non-scaling-stroke" fillRule="evenodd" />
              ))}
            </g>
          )}
        </svg>
        {ready.has(current.time) && <img className="weer-radar-img" src={frameUrl(current.time, loc)} alt="" />}
        <svg viewBox={`0 0 ${size} ${size}`} className="weer-radar-top" aria-hidden="true">
          <circle cx={size / 2} cy={size / 2} r={5} className="weer-radar-dot" />
        </svg>
      </div>
      <div className="weer-radar-bar">
        <Button onClick={() => setPlaying(!playing)} disabled={!allReady}>
          {playing ? t("weer.radar.pause") : t("weer.radar.play")}
        </Button>
        <input
          type="range"
          min={0}
          max={frames.length - 1}
          value={pos}
          aria-label={t("weer.radar.time")}
          onChange={(e) => {
            setPlaying(false);
            setPos(Number(e.target.value));
          }}
        />
        <span>{clock(current.time)}</span>
        {!allReady && <span className="muted">{t("weer.radar.loading", { n: ready.size, total: frames.length })}</span>}
      </div>
      <p className="muted weer-small">{index.attribution} · {t("weer.radar.past")}</p>
    </div>
  );
}
