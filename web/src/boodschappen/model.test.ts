import { describe, expect, it } from "vitest";
import { groupItems, type Item } from "./model";

const item = (name: string, category: string, checked = false): Item => ({
  id: name,
  name,
  amount: "",
  note: "",
  category,
  checked,
  checked_at: null,
  added_by: null,
  recipe: "",
  created_at: null,
});

describe("boodschappen per afdeling", () => {
  it("volgorde van de winkel, afgevinkt niet, onbekend achteraan", () => {
    const g = groupItems(
      [item("melk", "zuivel"), item("appels", "groenten-fruit"), item("x", "raar"), item("kaas", "zuivel", true), item("yoghurt", "zuivel")],
      ["groenten-fruit", "zuivel", "overig"],
    );
    expect(g.map((x) => x.category)).toEqual(["groenten-fruit", "zuivel", "raar"]);
    expect(g[1].items.map((i) => i.name)).toEqual(["melk", "yoghurt"]);
  });
});
