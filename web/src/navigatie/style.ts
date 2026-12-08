// De kaartstijl van Navigatie: de lagen van Protomaps (@protomaps/basemaps, BSD-3) op onze eigen
// tegels, lettertypes en iconen (alles van /api/v1/navigatie, ook offline). Puur: getest zonder
// MapLibre.
import { layers, namedFlavor } from "@protomaps/basemaps";
import type { StyleSpecification } from "maplibre-gl";
import { API, type Info } from "./api";

export const SOURCE = "protomaps";

export function mapStyle(info: Info, origin: string, dark: boolean): StyleSpecification {
  const flavor = dark ? "dark" : "light";
  return {
    version: 8,
    glyphs: `${origin}${API}/fonts/{fontstack}/{range}.pbf`,
    sprite: `${origin}${API}/sprites/${flavor}`,
    sources: {
      [SOURCE]: {
        type: "vector",
        tiles: [`${origin}${API}/tegels/{z}/{x}/{y}.mvt`],
        minzoom: 0,
        maxzoom: info.maxzoom,
        ...(info.bounds ? { bounds: info.bounds } : {}),
        attribution: info.attribution.join(" · "),
      },
    },
    layers: layers(SOURCE, namedFlavor(flavor), { lang: "nl" }) as StyleSpecification["layers"],
  };
}

/** Moet dit verzoek van MapLibre ons token meekrijgen? Alleen onze eigen API. */
export function needsToken(url: string, origin: string): boolean {
  return url.startsWith(`${origin}${API}/`);
}

/** De kleur van een verkeersmelding op de kaart. */
export const TRAFFIC_COLORS: Record<string, string> = {
  ongeval: "#d32f2f",
  file: "#e65100",
  afsluiting: "#6a1b9a",
  werken: "#f9a825",
  hindernis: "#ef6c00",
  weer: "#0277bd",
  evenement: "#2e7d32",
  omleiding: "#5d4037",
  snelheid: "#455a64",
  info: "#546e7a",
};

/** De meldingen als GeoJSON: een lijn als er meer punten zijn, anders een punt. */
export function trafficGeoJson(items: readonly { id: string; soort: string; titel: string; dicht: boolean; punten: [number, number][] }[]) {
  return {
    type: "FeatureCollection" as const,
    features: items.map((m) => ({
      type: "Feature" as const,
      id: m.id,
      properties: { id: m.id, soort: m.soort, titel: m.titel, dicht: m.dicht, kleur: TRAFFIC_COLORS[m.soort] ?? TRAFFIC_COLORS.info },
      geometry:
        m.punten.length > 1
          ? { type: "LineString" as const, coordinates: m.punten }
          : { type: "Point" as const, coordinates: m.punten[0] },
    })),
  };
}
