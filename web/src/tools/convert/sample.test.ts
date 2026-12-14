import { describe, expect, it } from "vitest";
import { SAMPLE_SIDE, samplePayload } from "./ImageConvert";

describe("voorbeeld vóór omzetten (punt 131)", () => {
  it("klein, zonder doelgrootte, de bewerkingen blijven", () => {
    const out = JSON.parse(samplePayload(JSON.stringify({ format: "jpg", target_kb: 200, blur: 3, max_side: 0 })));
    expect(out).toEqual({ format: "jpg", blur: 3, max_side: SAMPLE_SIDE });
  });
  it("een kleinere max_side blijft, een grotere niet", () => {
    expect(JSON.parse(samplePayload(JSON.stringify({ max_side: 200 }))).max_side).toBe(200);
    expect(JSON.parse(samplePayload(JSON.stringify({ max_side: 4000 }))).max_side).toBe(SAMPLE_SIDE);
  });
  it("formaten die de browser niet toont worden PNG", () => {
    for (const format of ["pdf", "ico", "tiff", "bmp", "avif"]) {
      expect(JSON.parse(samplePayload(JSON.stringify({ format }))).format).toBe("png");
    }
    expect(JSON.parse(samplePayload(JSON.stringify({ format: "webp" }))).format).toBe("webp");
  });
});
