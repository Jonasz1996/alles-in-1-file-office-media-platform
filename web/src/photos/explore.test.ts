import { describe, expect, it } from "vitest";
import { placeHref, THINGS, thingHref } from "./ExplorePage";

describe("Ontdekken", () => {
  it("opent zoeken op beeld met de vraag van een ding", () => {
    const href = thingHref("a photo of a dog");
    expect(href.startsWith("/zoeken?")).toBe(true);
    const q = new URLSearchParams(href.split("?")[1]);
    expect(q.get("mode")).toBe("image");
    expect(q.get("q")).toBe("a photo of a dog");
  });

  it("opent zoeken met het filter plaats, alleen foto's en video's", () => {
    const q = new URLSearchParams(placeHref(2759794).split("?")[1]);
    expect(q.get("place")).toBe("2759794");
    expect(q.getAll("type").sort()).toEqual(["image", "video"]);
  });

  it("heeft unieke onderwerpen", () => {
    const keys = THINGS.map(([k]) => k);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
