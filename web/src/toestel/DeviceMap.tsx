// De kaart van Toestel zoeken: de plek van het toestel met een cirkel voor de nauwkeurigheid, en
// als je dat vraagt de route van de laatste uren. SVG in Webmercator met zoomen (knoppen,
// wieltje, dubbelklik) en slepen, zoals de kaart van Sport. De tegels komen via de server
// (GET /toestel-zoeken/tiles/z/x/y, met het token) als object-URL, zodat de CSP 'self' blijft.
// Zonder kaartbron een raster.

import { type JSX, type PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n";
import { IconButton } from "../ui/Button";
import { metersPerPixel, tileUrl } from "./api";

const TILE = 256;
const MIN_Z = 2;
const MAX_Z = 19;
const PAD = 48;

export interface Spot {
  lat: number;
  lon: number;
}

export interface Here extends Spot {
  accuracy: number | null;
}

function worldX(lon: number, z: number): number {
  return ((lon + 180) / 360) * TILE * 2 ** z;
}

function worldY(lat: number, z: number): number {
  const r = (Math.max(-85.05, Math.min(85.05, lat)) * Math.PI) / 180;
  return ((1 - Math.asinh(Math.tan(r)) / Math.PI) / 2) * TILE * 2 ** z;
}

export interface View {
  z: number;
  /** Het midden in wereldpixels op zoom z */
  cx: number;
  cy: number;
}

/** Het venster voor deze plekken: alles erin (met wat rand), of rond één plek zo dat de cirkel
 * van de nauwkeurigheid erin past (hooguit zoom 17). Puur, getest in toestel.test.ts. */
export function fitView(spots: readonly Spot[], here: Here | null, w: number, h: number): View | null {
  const all = here ? [...spots, here] : [...spots];
  if (all.length === 0 || w <= 0 || h <= 0) return null;
  const lats = all.map((s) => s.lat);
  const lons = all.map((s) => s.lon);
  const n = Math.max(...lats);
  const s = Math.min(...lats);
  const e = Math.max(...lons);
  const west = Math.min(...lons);
  // Eén plek: zo ver inzoomen dat de cirkel (minstens 50 m) nog in beeld past
  const radius = here ? Math.max(here.accuracy ?? 0, 50) : 50;
  let z = 17;
  for (; z > MIN_Z; z--) {
    const dx = worldX(e, z) - worldX(west, z);
    const dy = worldY(s, z) - worldY(n, z);
    const r = here ? (2 * radius) / metersPerPixel(here.lat, z) : 0;
    if (dx + r <= w - 2 * PAD && dy + r <= h - 2 * PAD) break;
  }
  return { z, cx: (worldX(west, z) + worldX(e, z)) / 2, cy: (worldY(n, z) + worldY(s, z)) / 2 };
}

function rezoom(v: View, z: number, ax: number, ay: number): View {
  // ax, ay: het punt (in wereldpixels op v.z) dat op zijn plek blijft
  const nz = Math.max(MIN_Z, Math.min(MAX_Z, z));
  const f = 2 ** (nz - v.z);
  return { z: nz, cx: ax * f - (ax - v.cx), cy: ay * f - (ay - v.cy) };
}

/** Object-URL's van tegels, tot de kaart weggaat. */
class TileCache {
  private urls = new Map<string, string | null>();
  private pending = new Set<string>();
  private gone = false;
  constructor(private onLoad: () => void) {}
  get(z: number, x: number, y: number): string | null | undefined {
    const key = `${z}/${x}/${y}`;
    if (this.urls.has(key)) return this.urls.get(key);
    if (!this.pending.has(key)) {
      this.pending.add(key);
      void tileUrl(z, x, y).then((u) => {
        this.pending.delete(key);
        if (this.gone) {
          if (u) URL.revokeObjectURL(u);
          return;
        }
        this.urls.set(key, u);
        this.onLoad();
      });
    }
    return undefined;
  }
  dispose(): void {
    this.gone = true;
    for (const u of this.urls.values()) if (u) URL.revokeObjectURL(u);
    this.urls.clear();
  }
}

export function DeviceMap({
  trail,
  here,
  tiles,
  attribution,
  label,
  focusKey,
}: {
  /** De route, oudste eerst (leeg: geen route) */
  trail: readonly Spot[];
  here: Here | null;
  tiles: boolean;
  attribution: string | null;
  label: string;
  /** Verandert dit (een ander toestel, een nieuwe plek, de route aan of uit), dan opnieuw passend */
  focusKey: string;
}): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<View | null>(null);
  const [, setTick] = useState(0);
  const cache = useRef<TileCache | null>(null);
  const drag = useRef<{ x: number; y: number; v: View } | null>(null);
  const fitted = useRef<string | null>(null);

  if (!cache.current) cache.current = new TileCache(() => setTick((n) => n + 1));
  useEffect(() => () => cache.current?.dispose(), []);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (size.w <= 0 || size.h <= 0 || fitted.current === focusKey) return;
    const v = fitView(trail, here, size.w, size.h);
    if (v) {
      fitted.current = focusKey;
      setView(v);
    }
  }, [size, focusKey, trail, here]);

  const v = view;
  const ox = v ? v.cx - size.w / 2 : 0;
  const oy = v ? v.cy - size.h / 2 : 0;

  const path = useMemo(() => {
    if (!v || trail.length < 2) return "";
    let d = "";
    for (let i = 0; i < trail.length; i++) {
      const x = worldX(trail[i].lon, v.z) - ox;
      const y = worldY(trail[i].lat, v.z) - oy;
      d += `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    }
    return d;
  }, [v, ox, oy, trail]);

  function zoomBy(dz: number, sx = size.w / 2, sy = size.h / 2): void {
    setView((cur) => (cur ? rezoom(cur, cur.z + dz, cur.cx - size.w / 2 + sx, cur.cy - size.h / 2 + sy) : cur));
  }

  function onDown(e: ReactPointerEvent<SVGSVGElement>): void {
    if (!v) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, v };
  }

  function onMove(e: ReactPointerEvent<SVGSVGElement>): void {
    const d = drag.current;
    if (!d) return;
    setView({ ...d.v, cx: d.v.cx - (e.clientX - d.x), cy: d.v.cy - (e.clientY - d.y) });
  }

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let acc = 0;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      acc += e.deltaY;
      if (Math.abs(acc) < 80) return;
      const rect = el.getBoundingClientRect();
      zoomBy(acc < 0 ? 1 : -1, e.clientX - rect.left, e.clientY - rect.top);
      acc = 0;
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  });

  const images: JSX.Element[] = [];
  if (v && tiles && cache.current) {
    const n = 2 ** v.z;
    const x0 = Math.floor(ox / TILE);
    const y0 = Math.floor(oy / TILE);
    const x1 = Math.floor((ox + size.w) / TILE);
    const y1 = Math.floor((oy + size.h) / TILE);
    for (let ty = Math.max(0, y0); ty <= Math.min(n - 1, y1); ty++) {
      for (let tx = x0; tx <= x1; tx++) {
        const wx = ((tx % n) + n) % n;
        const href = cache.current.get(v.z, wx, ty);
        if (!href) continue;
        images.push(
          <image key={`${v.z}/${tx}/${ty}`} href={href} x={tx * TILE - ox} y={ty * TILE - oy} width={TILE} height={TILE} />,
        );
      }
    }
  }

  const mark = v && here ? [worldX(here.lon, v.z) - ox, worldY(here.lat, v.z) - oy] : null;
  const ring = v && here && here.accuracy ? here.accuracy / metersPerPixel(here.lat, v.z) : 0;

  return (
    <div className="tz-map" ref={box}>
      <svg
        role="img"
        aria-label={label}
        width={size.w}
        height={size.h}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={() => {
          drag.current = null;
        }}
        onDoubleClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          zoomBy(1, e.clientX - rect.left, e.clientY - rect.top);
        }}
      >
        {!tiles && (
          <>
            <defs>
              <pattern id="tz-grid" width="32" height="32" patternUnits="userSpaceOnUse">
                <path d="M32 0H0V32" className="tz-grid-line" />
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill="url(#tz-grid)" />
          </>
        )}
        {images}
        {path && <path d={path} className="tz-trail" />}
        {v &&
          trail.length > 1 &&
          trail.map((p, i) => (
            <circle
              key={`p${i}`}
              cx={worldX(p.lon, v.z) - ox}
              cy={worldY(p.lat, v.z) - oy}
              r={3}
              className="tz-trail-dot"
            />
          ))}
        {mark && ring > 4 && <circle cx={mark[0]} cy={mark[1]} r={ring} className="tz-accuracy" />}
        {mark && (
          <>
            <circle cx={mark[0]} cy={mark[1]} r={14} className="tz-pulse" />
            <circle cx={mark[0]} cy={mark[1]} r={8} className="tz-here" />
          </>
        )}
      </svg>
      {!here && <p className="tz-map-empty">{t("toestel.map.noLocation")}</p>}
      <div className="tz-map-tools">
        <IconButton icon="zoom-in" label={t("toestel.map.zoomIn")} onClick={() => zoomBy(1)} />
        <IconButton icon="zoom-out" label={t("toestel.map.zoomOut")} onClick={() => zoomBy(-1)} />
        <IconButton
          icon="fullscreen"
          label={t("toestel.map.fit")}
          onClick={() => {
            const fit = fitView(trail, here, size.w, size.h);
            if (fit) setView(fit);
          }}
        />
      </div>
      {tiles && attribution && <div className="tz-map-attribution">{attribution}</div>}
    </div>
  );
}
