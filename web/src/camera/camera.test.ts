import { describe, expect, it } from "vitest";
import { dayRange, freeId, newCamera, seek, type Segment, segmentUrl, slug, span, withoutLogin } from "./api";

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
});
