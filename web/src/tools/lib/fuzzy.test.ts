import { describe, expect, it } from "vitest";
import { distance, score, wordScore } from "./fuzzy";

describe("zoeken met een tikfout", () => {
  it("telt omwisselen als één fout", () => {
    expect(distance("hiec", "heic")).toBe(1);
    expect(distance("pdff", "pdf")).toBe(1);
    expect(distance("abcd", "wxyz")).toBe(2);
  });

  it("vindt exact, met één fout, of niet", () => {
    const hay = "afbeelding omzetten heic jpg png";
    expect(wordScore(hay, "heic")).toBe(2);
    expect(wordScore(hay, "hiec")).toBe(1);
    expect(wordScore(hay, "afbeeldnig")).toBe(1); // ook bij een lang woord
    expect(wordScore(hay, "omzt")).toBe(1); // het begin van een woord
    expect(wordScore(hay, "jgp")).toBe(0); // kort: geen tikfout toegestaan
    expect(score(hay, ["heic", "jpg"])).toBe(2);
    expect(score(hay, ["hiec", "jpg"])).toBe(1);
    expect(score(hay, ["hiec", "wxyz"])).toBe(0);
  });
});
