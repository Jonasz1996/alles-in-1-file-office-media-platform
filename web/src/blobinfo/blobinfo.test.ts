import { beforeAll, describe, expect, it } from "vitest";
import { loadAreas } from "../i18n";
import { copiesText, hue } from "./BlobInfoDialog";

describe("blobinfo", () => {
  beforeAll(async () => {
    await loadAreas(["blobinfo"]);
  });

  it("geeft dezelfde inhoud altijd dezelfde kleur", () => {
    expect(hue("00ff00aa")).toBe(hue("00ff00bb"));
    expect(hue("ffffff00")).toBe(0xffffff % 360);
  });

  it("toont kopieën, verhuizing, NAS en onbekend", () => {
    expect(copiesText({ place: "blobs-r2", copies: 2, target: 2, nas: false })).toBe("2×");
    expect(copiesText({ place: "blobs", copies: 2, target: 3, nas: false })).toBe("2× → 3×");
    expect(copiesText({ place: "blobs", copies: 1, target: null, nas: true })).toBe("1× (op de NAS)");
    expect(copiesText({ place: "blobs", copies: null, target: null, nas: false })).toBe("onbekend");
    expect(copiesText({ place: "", copies: 0, target: null, nas: false })).toBe("niet gevonden");
  });
});
