import { describe, expect, it } from "vitest";
import { appendPage, nextTurn } from "./PageThumbs";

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
