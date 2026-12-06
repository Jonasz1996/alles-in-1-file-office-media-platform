import { describe, expect, it } from "vitest";
import type { SourceDef, Tile } from "./api";
import { niceTicks, seriesOf, steadyWidth } from "./charts";
import { effective } from "./InsightsPage";

const files: SourceDef = {
  key: "bestanden",
  label: "Bestanden",
  label_en: "Files",
  admin: false,
  all_time: true,
  per_user: true,
  measures: [{ key: "size", label: "Grootte", label_en: "Size", unit: "bytes" }],
  dims: [{ key: "type", label: "Soort", label_en: "Type" }],
};

const tile = (o: Partial<Tile> = {}): Tile => ({
  id: "t",
  title: "",
  chart: "bar",
  x: 0,
  y: 0,
  w: 6,
  h: 4,
  query: { source: "bestanden", measure: "size", group: "type", hours: null },
  ...o,
});

describe("inzichten", () => {
  it("de filters van het dashboard komen in de vraag van een tegel", () => {
    const q = effective(tile(), files, { hours: 24, userId: "u1", cross: { dim: "type", value: "image" } });
    expect(q.hours).toBe(24);
    expect(q.user_id).toBe("u1");
    expect(q.filters).toEqual({ type: ["image"] });
  });

  it("een tegel met eigen periode houdt die; een kruisfilter op een onbekende indeling niet", () => {
    const q = effective(tile({ own_period: true }), files, { hours: 24, userId: null, cross: { dim: "node", value: "a" } });
    expect(q.hours).toBeNull();
    expect(q.user_id).toBeUndefined();
    expect(q.filters).toEqual({});
  });

  it("mooie stappen op de y-as", () => {
    expect(niceTicks(87)).toEqual([0, 25, 50, 75, 100]);
    expect(niceTicks(0)).toEqual([0, 1]);
  });

  it("reeksen op naam: de kleur volgt de naam, niet de rang", () => {
    const rows = [
      { key: "a", series: "video", value: 9 },
      { key: "a", series: "image", value: 1 },
    ];
    expect(seriesOf(rows)).toEqual(["image", "video"]);
  });
});

describe("grafieken schokken niet (bug 17)", () => {
  it("een verschil van hooguit 2 px verandert de breedte niet", () => {
    expect(steadyWidth(400, 401)).toBe(400);
    expect(steadyWidth(400, 385)).toBe(385);
    expect(steadyWidth(0, 1)).toBe(1);
  });
});
