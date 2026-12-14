import { describe, expect, it } from "vitest";
import { distance, duration, meters, nearestIndex, nextStep, type Route, size } from "./api";
import { mapStyle, needsToken, SOURCE, trafficGeoJson } from "./style";

const info = {
  regions: [{ id: "belgie", name: "België" }],
  bounds: [2.5, 49.48, 6.42, 51.52] as [number, number, number, number],
  maxzoom: 15,
  center: [4.47, 50.65, 8] as [number, number, number],
  routing: true,
  traffic: true,
  attribution: ["© OpenStreetMap-bijdragers (ODbL)", "Kaart: Protomaps"],
  admin: false,
};

describe("navigatie", () => {
  it("de stijl gebruikt alleen onze eigen API (offline)", () => {
    const s = mapStyle(info, "https://media.example", false);
    expect(s.glyphs).toBe("https://media.example/api/v1/navigatie/fonts/{fontstack}/{range}.pbf");
    expect(s.sprite).toBe("https://media.example/api/v1/navigatie/sprites/light");
    const src = s.sources[SOURCE] as { tiles: string[]; maxzoom: number; bounds: number[] };
    expect(src.tiles).toEqual(["https://media.example/api/v1/navigatie/tegels/{z}/{x}/{y}.mvt"]);
    expect(src.maxzoom).toBe(15);
    expect(src.bounds).toEqual(info.bounds);
    expect(s.layers.length).toBeGreaterThan(20);
    expect(mapStyle(info, "https://media.example", true).sprite).toMatch(/sprites\/dark$/);
    expect(JSON.stringify(s)).not.toMatch(/https:\/\/(?!media\.example)/);
  });

  it("alleen onze API krijgt het token", () => {
    expect(needsToken("https://m.example/api/v1/navigatie/tegels/1/2/3.mvt", "https://m.example")).toBe(true);
    expect(needsToken("https://m.example/api/v1/files", "https://m.example")).toBe(false);
    expect(needsToken("https://evil.example/api/v1/navigatie/x", "https://m.example")).toBe(false);
  });

  it("verkeer als GeoJSON", () => {
    const g = trafficGeoJson([
      { id: "a", soort: "ongeval", titel: "Ongeval", dicht: false, punten: [[4, 51]] },
      { id: "b", soort: "afsluiting", titel: "Weg afgesloten", dicht: true, punten: [[4, 51], [4.1, 51.1]] },
    ]);
    expect(g.features[0].geometry).toEqual({ type: "Point", coordinates: [4, 51] });
    expect(g.features[1].geometry.type).toBe("LineString");
    expect(g.features[1].properties.kleur).toBe("#6a1b9a");
  });

  it("teksten en afstanden", () => {
    expect(duration(59 * 60)).toBe("59 min");
    expect(duration(65 * 60)).toBe("1 u 05");
    expect(distance(0.234)).toBe("230 m");
    expect(size(1_500_000_000)).toBe("1,5 GB");
    expect(size(900_000_000)).toBe("900 MB");
    expect(Math.round(meters([4, 51], [4, 51.001]))).toBe(111);
  });

  it("volgende stap en waar je bent op de lijn", () => {
    const route: Route = {
      km: 1,
      s: 100,
      lijn: [[4, 51], [4.001, 51], [4.002, 51], [4.003, 51]],
      stappen: [
        { tekst: "Vertrek", spraak: "", km: 0.1, s: 10, type: 1, straat: "", i: 0 },
        { tekst: "Sla rechtsaf", spraak: "Sla rechtsaf", km: 0.1, s: 10, type: 10, straat: "", i: 2 },
        { tekst: "Aangekomen", spraak: "", km: 0, s: 0, type: 4, straat: "", i: 3 },
      ],
      verkeer: [],
      vertraging_s: 0,
    };
    expect(nearestIndex(route.lijn, [4.0011, 51.00001]).i).toBe(1);
    const n = nextStep(route, 1);
    expect(n.step?.tekst).toBe("Sla rechtsaf");
    expect(Math.round(n.meters)).toBe(70);
    expect(nextStep(route, 3).step).toBeNull();
  });
});
