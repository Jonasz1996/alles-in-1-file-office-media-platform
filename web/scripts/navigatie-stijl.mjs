// De kaartstijl van Navigatie voor de Android-app (fase 2, docs/navigatie.md): de lagen van
// @protomaps/basemaps als JSON naast de API (api/app/navigatie/stijl/<smaak>.json), zodat de
// server ze kan geven zonder Node. Opnieuw maken na een update van @protomaps/basemaps:
//   npm run navigatie:stijl
// Een test (scripts/navigatie-stijl.test.mjs) faalt als de bestanden niet meer kloppen.
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { layers, namedFlavor } from "@protomaps/basemaps";

export const SOURCE = "protomaps";
export const FLAVORS = ["light", "dark"];
export const OUT = join(dirname(fileURLToPath(import.meta.url)), "../../api/app/navigatie/stijl");

export function flavorLayers(flavor) {
  return layers(SOURCE, namedFlavor(flavor), { lang: "nl" });
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  mkdirSync(OUT, { recursive: true });
  for (const f of FLAVORS) {
    writeFileSync(join(OUT, `${f}.json`), JSON.stringify(flavorLayers(f)) + "\n");
    console.log(`${f}.json`);
  }
}
