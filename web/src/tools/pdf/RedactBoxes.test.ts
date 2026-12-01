import { describe, expect, it } from "vitest";
import { addBox } from "./RedactBoxes";

describe("addBox", () => {
  it("voegt een vak toe met het paginanummer", () => {
    expect(addBox([], 2, { x: 0.1, y: 0.2, w: 0.3, h: 0.1 })).toEqual([{ page: 2, x: 0.1, y: 0.2, w: 0.3, h: 0.1 }]);
  });

  it("negeert een klik zonder slepen", () => {
    expect(addBox([], 1, { x: 0.5, y: 0.5, w: 0.005, h: 0.005 })).toEqual([]);
  });

  it("houdt het bij 500 vakken", () => {
    const many = Array.from({ length: 500 }, () => ({ page: 1, x: 0, y: 0, w: 0.1, h: 0.1 }));
    expect(addBox(many, 1, { x: 0, y: 0, w: 0.5, h: 0.5 })).toHaveLength(500);
  });
});
