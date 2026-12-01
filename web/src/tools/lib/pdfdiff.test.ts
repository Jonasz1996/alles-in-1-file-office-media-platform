import { describe, expect, it } from "vitest";
import { hunks, withPages } from "./pdfdiff";

describe("PDF's vergelijken", () => {
  it("pagina's en alleen de verschillen", () => {
    const a = withPages("een\ntwee\ndrie\nvier\nvijf\nzes\n\f\nzeven\nacht", "##");
    const b = withPages("een\ntwee\ndrie\nvier\nvijf\nzes\n\f\nzeven\nnegen", "##");
    expect(a.split("\n")[0]).toBe("## 1");
    const h = hunks(a, b, "##", 1)!;
    expect(h).toHaveLength(1);
    expect(h[0].page).toBe("## 2");
    expect(h[0].lines.map((l) => `${l.kind}:${l.text}`)).toEqual(["same:zeven", "del:acht", "add:negen"]);
    expect(hunks(a, a, "##")).toEqual([]);
  });
});
