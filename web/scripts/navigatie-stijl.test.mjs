// De lagen voor de Android-app (api/app/navigatie/stijl) moeten dezelfde zijn als die van de
// web-app; anders: npm run navigatie:stijl.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { FLAVORS, OUT, flavorLayers } from "./navigatie-stijl.mjs";

describe("navigatie stijl voor de app", () => {
  it.each(FLAVORS)("%s.json is bij", (flavor) => {
    const file = JSON.parse(readFileSync(join(OUT, `${flavor}.json`), "utf8"));
    expect(file).toEqual(JSON.parse(JSON.stringify(flavorLayers(flavor))));
  });
});
