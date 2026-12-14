// MapLibre voor Navigatie: een eigen chunk (± 300 kB gzip), alleen geladen op /navigatie (en nooit
// als de plugin uit staat). De worker van MapLibre is een apart bestand van dezelfde origin
// (CSP worker-src 'self'). Alles wat MapLibre van onze API haalt, krijgt het token mee.
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, LngLatBoundsLike, Map as MlMap } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Info, Melding, Place, Route } from "./api";
import { mapStyle, needsToken, trafficGeoJson } from "./style";

maplibregl.setWorkerUrl(workerUrl);

export interface KaartOptions {
  dark: boolean;
  token: () => string | null;
  onClick: (lon: number, lat: number) => void;
  onMoveEnd: () => void;
}

export interface KaartApi {
  setPoints(from: Place | null, to: Place | null): void;
  setRoutes(routes: Route[], chosen: number): void;
  setTraffic(items: Melding[]): void;
  fit(line: [number, number][]): void;
  follow(pos: [number, number], heading: number | null): void;
  bbox(): [number, number, number, number];
  remove(): void;
}

const EMPTY = { type: "FeatureCollection" as const, features: [] };

function marker(kind: "from" | "to"): HTMLElement {
  const el = document.createElement("div");
  el.className = `nav-marker nav-marker-${kind}`;
  return el;
}

export function openMap(el: HTMLElement, info: Info, opts: KaartOptions): Promise<KaartApi> {
  const origin = window.location.origin;
  const [lon, lat, zoom] = info.center ?? [4.47, 50.65, 7];
  const map: MlMap = new maplibregl.Map({
    container: el,
    style: mapStyle(info, origin, opts.dark),
    center: [lon, lat],
    zoom,
    maxZoom: 19,
    attributionControl: { compact: true },
    transformRequest: (url: string) => {
      const token = opts.token();
      return needsToken(url, origin) && token ? { url, headers: { Authorization: `Bearer ${token}` } } : { url };
    },
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
  map.on("click", (e) => opts.onClick(e.lngLat.lng, e.lngLat.lat));
  map.on("moveend", () => opts.onMoveEnd());
  const markers = { from: null as maplibregl.Marker | null, to: null as maplibregl.Marker | null, me: null as maplibregl.Marker | null };

  // Een ontbrekende tegel, letter of icoon is geen reden om de kaart op te geven: alleen loggen
  map.on("error", (e) => console.warn("kaart:", e.error?.message ?? e));
  return new Promise((resolve) => {
    map.once("load", () => {
      map.addSource("routes", { type: "geojson", data: EMPTY });
      map.addSource("verkeer", { type: "geojson", data: EMPTY });
      map.addLayer({
        id: "route-alt",
        type: "line",
        source: "routes",
        filter: ["!=", ["get", "on"], true],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#8a99ad", "line-width": 5, "line-opacity": 0.8 },
      });
      map.addLayer({
        id: "route-on",
        type: "line",
        source: "routes",
        filter: ["==", ["get", "on"], true],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#1a73e8", "line-width": 7 },
      });
      map.addLayer({
        id: "verkeer-lijn",
        type: "line",
        source: "verkeer",
        filter: ["==", ["geometry-type"], "LineString"],
        paint: { "line-color": ["get", "kleur"], "line-width": 5, "line-opacity": 0.85 },
      });
      map.addLayer({
        id: "verkeer-punt",
        type: "circle",
        source: "verkeer",
        paint: {
          "circle-color": ["get", "kleur"],
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, 3, 14, 8],
          "circle-stroke-color": "#fff",
          "circle-stroke-width": 1.5,
        },
      });
      const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: true });
      for (const layer of ["verkeer-punt", "verkeer-lijn"]) {
        map.on("click", layer, (e) => {
          const f = e.features?.[0];
          if (!f) return;
          const node = document.createElement("strong");
          node.textContent = String(f.properties?.titel ?? "");
          popup.setLngLat(e.lngLat).setDOMContent(node).addTo(map);
        });
      }

      resolve({
        setPoints(from, to) {
          for (const [key, place] of [
            ["from", from],
            ["to", to],
          ] as const) {
            markers[key]?.remove();
            markers[key] = place ? new maplibregl.Marker({ element: marker(key) }).setLngLat([place.lon, place.lat]).addTo(map) : null;
          }
        },
        setRoutes(routes, chosen) {
          (map.getSource("routes") as GeoJSONSource | undefined)?.setData({
            type: "FeatureCollection",
            // De gekozen route als laatste: die ligt bovenaan
            features: routes
              .map((r, i) => ({ r, i }))
              .sort((a, b) => Number(a.i === chosen) - Number(b.i === chosen))
              .map(({ r, i }) => ({
                type: "Feature" as const,
                properties: { on: i === chosen },
                geometry: { type: "LineString" as const, coordinates: r.lijn },
              })),
          });
        },
        setTraffic(items) {
          (map.getSource("verkeer") as GeoJSONSource | undefined)?.setData(trafficGeoJson(items));
        },
        fit(line) {
          if (line.length < 2) return;
          let w = 180;
          let s = 90;
          let e = -180;
          let n = -90;
          for (const [x, y] of line) {
            w = Math.min(w, x);
            e = Math.max(e, x);
            s = Math.min(s, y);
            n = Math.max(n, y);
          }
          map.fitBounds([w, s, e, n] as LngLatBoundsLike, { padding: 60, duration: 600 });
        },
        follow(pos, heading) {
          if (!markers.me) {
            const el = document.createElement("div");
            el.className = "nav-me";
            markers.me = new maplibregl.Marker({ element: el, rotationAlignment: "map" }).setLngLat(pos).addTo(map);
          } else markers.me.setLngLat(pos);
          if (heading != null && !Number.isNaN(heading)) markers.me.setRotation(heading);
          map.easeTo({ center: pos, zoom: Math.max(map.getZoom(), 16), bearing: heading ?? map.getBearing(), pitch: 45, duration: 800 });
        },
        bbox() {
          const b = map.getBounds();
          return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
        },
        remove() {
          map.remove();
        },
      });
    });
  });
}
