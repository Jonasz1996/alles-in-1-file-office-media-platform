import { describe, expect, it } from "vitest";
import { type Game, gameHref, matching } from "./GamesPage";

const game = (name: string, dir = true): Game => ({
  id: name,
  name,
  dir,
  size: 1,
  files: 1,
  modified_at: null,
  cover: null,
});

describe("Games", () => {
  it("een map opent zichzelf, een los bestand de map van de bibliotheek", () => {
    expect(gameHref({ root_id: "root" }, { id: "zelda", dir: true })).toBe("/map/zelda");
    expect(gameHref({ root_id: "root" }, { id: "tetris", dir: false })).toBe("/map/root");
  });
  it("zoeken zonder hoofdletters en accenten", () => {
    const all = [game("Pokémon Rood"), game("Zelda"), game("tetris.nes", false)];
    expect(matching(all, "pokemon").map((g) => g.name)).toEqual(["Pokémon Rood"]);
    expect(matching(all, "  ").length).toBe(3);
  });
});
