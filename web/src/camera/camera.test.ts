import { describe, expect, it } from "vitest";
import {
  clipUrl,
  dayRange,
  days,
  freeId,
  newCamera,
  pinsIn,
  runs,
  seek,
  type Segment,
  segmentUrl,
  slug,
  span,
  timeOn,
  withoutLogin,
} from "./api";

const seg = (start: number, end: number, name = `2026-12-07/${start}.mp4`): Segment => ({ name, start, end, size: 1 });

describe("camera", () => {
  it("dag in lokale tijd", () => {
    const [a, b] = dayRange(new Date(2026, 11, 7, 15, 30).getTime() / 1000);
    expect(new Date(a * 1000).getHours()).toBe(0);
    expect(b - a).toBeGreaterThanOrEqual(23 * 3600);
    expect(new Date(b * 1000).getDate()).toBe(8);
  });

  it("stuk in procent, afgekapt", () => {
    expect(span(0, 50, 0, 100)).toEqual({ left: 0, width: 50 });
    expect(span(-10, 10, 0, 100)).toEqual({ left: 0, width: 10 });
    expect(span(100, 110, 0, 100)).toBeNull();
    expect(span(10, 10.001, 0, 100)?.width).toBe(0.15);
  });

  it("zoeken in de stukken", () => {
    const s = [seg(100, 160), seg(160, 220), seg(400, 460)];
    expect(seek(s, 130)).toEqual({ index: 0, offset: 30 });
    expect(seek(s, 160)).toEqual({ index: 1, offset: 0 });
    expect(seek(s, 300)).toEqual({ index: 2, offset: 0 });
    expect(seek(s, 500)).toBeNull();
    expect(seek(s, 50)).toEqual({ index: 0, offset: 0 });
  });

  it("ids en adressen", () => {
    expect(slug("Voordeur Één!")).toBe("voordeur-een");
    expect(slug("***")).toBe("camera");
    expect(freeId("Tuin", ["tuin", "tuin-2"])).toBe("tuin-3");
    expect(newCamera("Oprit", []).id).toBe("oprit");
    expect(segmentUrl("k", "tuin", { name: "2026-12-07/101500.mp4" })).toBe(
      "/api/v1/camera/media/k/tuin/segments/2026-12-07/101500.mp4",
    );
    expect(withoutLogin("rtsp://admin:pw@10.0.0.5:554/s1")).toBe("rtsp://10.0.0.5:554/s1");
  });
  // Opnames beheren (Jonas 8-12): stukken die op elkaar volgen zijn één opname in de lijst
  it("aaneengesloten opnames", () => {
    const s = [seg(400, 460), seg(100, 160), seg(170, 230), seg(1000, 1060)];
    expect(runs(s)).toEqual([
      { start: 100, end: 230, size: 2, segments: 2 },
      { start: 400, end: 460, size: 1, segments: 1 },
      { start: 1000, end: 1060, size: 1, segments: 1 },
    ]);
    expect(runs(s, 200).length).toBe(2);
    expect(runs([])).toEqual([]);
  });

  it("vastgezette stukken die een stuk raken", () => {
    const pins = [
      { id: 1, start: 100, end: 200, note: "", created: 0 },
      { id: 2, start: 300, end: 400, note: "", created: 0 },
    ];
    expect(pinsIn(pins, 150, 160).map((p) => p.id)).toEqual([1]);
    expect(pinsIn(pins, 200, 300)).toEqual([]);
    expect(pinsIn(pins, 0, 1000).map((p) => p.id)).toEqual([1, 2]);
    expect(pinsIn(undefined, 0, 10)).toEqual([]);
  });

  it("uren per dag in lokale tijd, nieuwste eerst", () => {
    const at = (d: number, h: number) => new Date(2026, 11, d, h).getTime() / 1000;
    const hour = (start: number, bytes: number, events = 0) => ({ start, segments: 2, seconds: 120, bytes, events });
    const out = days([hour(at(7, 1), 10), hour(at(7, 23), 5, 2), hour(at(8, 0), 7, 1)]);
    expect(out.map((d) => new Date(d.start * 1000).getDate())).toEqual([8, 7]);
    expect(out[1]).toMatchObject({ segments: 4, seconds: 240, bytes: 15, events: 2 });
    expect(out[0]).toMatchObject({ bytes: 7, events: 1 });
  });

  it("een tijd op de dag en het adres van een stuk", () => {
    const [day] = dayRange(new Date(2026, 11, 7, 12).getTime() / 1000);
    expect(timeOn(day, "08:10")).toBe(new Date(2026, 11, 7, 8, 10).getTime() / 1000);
    expect(timeOn(day, "24:00")).toBeNull();
    expect(timeOn(day, "8u10")).toBeNull();
    expect(clipUrl("k", "tuin", 100.4, 200.2)).toBe("/api/v1/camera/media/k/tuin/clip.mp4?from=100&to=201");
    expect(clipUrl("k", "tuin", 100, 200, true)).toBe(
      "/api/v1/camera/media/k/tuin/clip.mp4?from=100&to=200&download=1",
    );
  });
});
