import { describe, expect, it } from "vitest";
import { collageParts, moveItem } from "./Collage";

const file = (name: string) => new File(["x"], name);

describe("collageParts", () => {
  it("zet uploads en ids apart en onthoudt de volgorde", () => {
    const a = file("a.png");
    const c = file("c.png");
    const parts = collageParts([
      { key: "1", name: "b", id: "id-b" },
      { key: "2", name: "a", file: a },
      { key: "3", name: "d", id: "id-d" },
      { key: "4", name: "c", file: c },
    ]);
    expect(parts.files).toEqual([a, c]);
    expect(parts.ids).toEqual(["id-b", "id-d"]);
    // [uploads..., ids...] = [a, c, b, d]; de lijst is b, a, d, c
    expect(parts.order).toEqual([2, 0, 3, 1]);
  });
});

describe("moveItem", () => {
  it("schuift op en neer, niet buiten de lijst", () => {
    expect(moveItem([1, 2, 3], 2, -1)).toEqual([1, 3, 2]);
    expect(moveItem([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moveItem([1, 2, 3], 0, -1)).toEqual([1, 2, 3]);
  });
});
