import { describe, expect, it } from "vitest";
import { facts, type Info } from "./FilmInfo";

const base: Info = {
  kind: "movie",
  tmdb: "603",
  tagline: null,
  status: "Released",
  genres: ["Actie"],
  rating: 8.2,
  votes: 1200,
  language: "en",
  countries: ["US"],
  studios: [],
  directors: ["Regisseur"],
  writers: [],
  creators: [],
  networks: [],
  cast: [],
  trailer: null,
  imdb: null,
  released: "1999-03-31",
  ended: null,
  runtime: 136,
  budget: null,
  revenue: null,
  seasons: null,
  episodes: null,
};

describe("filminfo", () => {
  it("toont alleen de feiten die er zijn", () => {
    const keys = facts(base).map(([k]) => k);
    expect(keys).toContain("filminfo.directors");
    expect(keys).toContain("filminfo.runtime");
    expect(keys).not.toContain("filminfo.writers");
    expect(keys).not.toContain("filminfo.budget");
    expect(keys).not.toContain("filminfo.lastAired");
  });

  it("een serie: eerste uitzending en seizoenen", () => {
    const keys = facts({ ...base, kind: "tv", seasons: 3, episodes: 30, ended: "2003-01-01", runtime: null }).map(
      ([k]) => k,
    );
    expect(keys).toContain("filminfo.firstAired");
    expect(keys).toContain("filminfo.lastAired");
    expect(keys).toContain("filminfo.seasons");
  });
});
