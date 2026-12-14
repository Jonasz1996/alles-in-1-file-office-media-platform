import { describe, expect, it } from "vitest";
import { counts, diffLines, lines, sideBySide } from "./diff";

function apply(ops: NonNullable<ReturnType<typeof diffLines>>): { a: string[]; b: string[] } {
  return {
    a: ops.filter((o) => o.kind !== "add").map((o) => o.text),
    b: ops.filter((o) => o.kind !== "del").map((o) => o.text),
  };
}

describe("diffLines (punt 44)", () => {
  it("geeft stappen die van a naar b gaan, en zo weinig mogelijk", () => {
    const a = lines("a\nb\nc\nd\ne\n");
    const b = lines("a\nB\nc\ne\nf\n");
    const ops = diffLines(a, b);
    expect(ops).not.toBeNull();
    expect(apply(ops!)).toEqual({ a, b });
    expect(counts(ops!)).toEqual({ added: 2, removed: 2 });
  });

  it("werkt met lege teksten en willekeurige inhoud", () => {
    expect(diffLines([], [])).toEqual([]);
    expect(diffLines([], ["x"])).toEqual([{ kind: "add", text: "x" }]);
    expect(diffLines(["x"], [])).toEqual([{ kind: "del", text: "x" }]);
    let seed = 7;
    const rnd = () => (seed = (seed * 1103515245 + 12345) % 2 ** 31) % 4;
    for (let t = 0; t < 50; t++) {
      const a = Array.from({ length: 30 }, () => String(rnd()));
      const b = Array.from({ length: 25 }, () => String(rnd()));
      const ops = diffLines(a, b)!;
      expect(apply(ops)).toEqual({ a, b });
    }
  });

  it("stopt bij te veel verschillen", () => {
    const a = Array.from({ length: 100 }, (_, i) => `a${i}`);
    const b = Array.from({ length: 100 }, (_, i) => `b${i}`);
    expect(diffLines(a, b, 50)).toBeNull();
  });

  it("CRLF en de laatste regel", () => {
    expect(lines("a\r\nb\r\n")).toEqual(["a", "b"]);
    expect(lines("a\rb")).toEqual(["a", "b"]);
  });

  it("naast elkaar: een gewijzigde regel op dezelfde hoogte", () => {
    const rows = sideBySide(diffLines(["a", "b", "c"], ["a", "B", "c", "d"])!);
    expect(rows.map((r) => [r.left?.text ?? null, r.right?.text ?? null])).toEqual([
      ["a", "a"],
      ["b", "B"],
      ["c", "c"],
      [null, "d"],
    ]);
    expect(rows[1].left?.kind).toBe("del");
    expect(rows[3].right).toEqual({ n: 4, text: "d", kind: "add" });
  });
});

describe("collapse (punt 44)", () => {
  it("klapt lange gelijke stukken in, met context rond een verschil", async () => {
    const { collapse } = await import("./CompareDialog");
    const a = Array.from({ length: 20 }, (_, i) => `r${i}`);
    const b = [...a];
    b[10] = "anders";
    const pieces = collapse(sideBySide(diffLines(a, b)!), 2);
    expect(pieces.map((p) => ("hidden" in p ? `-${p.hidden}` : `${p.rows.length}`))).toEqual(["-8", "5", "-7"]);
  });
});
