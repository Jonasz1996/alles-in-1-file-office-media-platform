import { describe, expect, it } from "vitest";
import { stillHidden } from "./TorrentBar";

describe("de downloadbalk sluiten (bug 15)", () => {
  it("blijft weg tot er een nieuwe download bij komt", () => {
    const hidden = new Set(["a", "b"]);
    expect(stillHidden(hidden, ["a", "b"])).toBe(true);
    expect(stillHidden(hidden, ["b"])).toBe(true);
    expect(stillHidden(hidden, ["b", "c"])).toBe(false);
    expect(stillHidden(new Set(), ["a"])).toBe(false);
  });
});
