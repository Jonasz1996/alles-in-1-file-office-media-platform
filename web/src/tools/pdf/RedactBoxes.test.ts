import { describe, expect, it } from "vitest";
import { addBox, typedBox } from "./RedactBoxes";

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

describe("typedBox", () => {
  it("rekent procenten om en houdt het vak op de pagina", () => {
    expect(typedBox({ x: 10, y: 20, w: 30, h: 40 })).toEqual({ x: 0.1, y: 0.2, w: 0.3, h: 0.4 });
    expect(typedBox({ x: 90, y: 95, w: 50, h: 50 })).toEqual({ x: 0.9, y: 0.95, w: 0.09999999999999998, h: 0.050000000000000044 });
  });
});
