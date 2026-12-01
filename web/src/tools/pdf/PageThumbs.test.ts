import { describe, expect, it } from "vitest";
import { appendPage, cacheGet, cachePut, moveTo, nextTurn, orderToSpec } from "./PageThumbs";

describe("appendPage", () => {
  it("zet een nummer achteraan", () => {
    expect(appendPage("", 3)).toBe("3");
    expect(appendPage("1-3", 5)).toBe("1-3, 5");
    expect(appendPage("1-3, ", 5)).toBe("1-3, 5");
  });
});

describe("nextTurn", () => {
  it("draait per klik een kwartslag en vergeet 0", () => {
    let turns: Record<number, number> = {};
    turns = nextTurn(turns, 2);
    expect(turns).toEqual({ 2: 90 });
    turns = nextTurn(nextTurn(nextTurn(turns, 2), 2), 2);
    expect(turns).toEqual({});
  });
});

describe("orderToSpec", () => {
  it("maakt van opeenvolgende pagina's een bereik, ook achteruit", () => {
    expect(orderToSpec([1, 2, 3, 4])).toBe("1-4");
    expect(orderToSpec([3, 1, 2, 4, 5])).toBe("3, 1-2, 4-5");
    expect(orderToSpec([5, 4, 3, 1])).toBe("5-3, 1");
    expect(orderToSpec([2, 2, 7])).toBe("2, 2, 7");
    expect(orderToSpec([])).toBe("");
  });
});

describe("moveTo", () => {
  it("verplaatst een item en laat ongeldige plaatsen staan", () => {
    expect(moveTo([1, 2, 3, 4], 3, 0)).toEqual([4, 1, 2, 3]);
    expect(moveTo([1, 2, 3, 4], 0, 2)).toEqual([2, 3, 1, 4]);
    const same = [1, 2];
    expect(moveTo(same, 0, 5)).toBe(same);
  });
});

describe("cache", () => {
  it("bewaart de laatste vier bestanden en vergeet het oudst gebruikte", () => {
    for (const k of ["a", "b", "c", "d"]) cachePut(k, { thumbs: [k], pages: 1 });
    expect(cacheGet("a")?.thumbs).toEqual(["a"]); // a is nu het laatst gebruikt
    cachePut("e", { thumbs: ["e"], pages: 1 });
    expect(cacheGet("b")).toBeUndefined();
    expect(cacheGet("a")).toBeDefined();
    expect(cacheGet("e")?.pages).toBe(1);
  });
});
