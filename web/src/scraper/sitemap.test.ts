import { describe, expect, it } from "vitest";
import {
  columnsFrom,
  columnsOf,
  idProblem,
  newSelector,
  pageParents,
  parentOptions,
  parseSitemap,
  ROOT,
  removeSelector,
  replaceSelector,
  type SitemapSelector,
  sitemapColumns,
  slug,
  toSitemap,
  tree,
  uniqueId,
  withType,
} from "./sitemap";

const sel = (id: string, type: string, parents: string[], extra: Partial<SitemapSelector> = {}): SitemapSelector => ({
  id,
  type,
  parentSelectors: parents,
  selector: "x",
  multiple: false,
  ...extra,
});

const SITEMAP: SitemapSelector[] = [
  sel("paginering", "SelectorPagination", [ROOT, "paginering"]),
  sel("product", "SelectorElement", ["paginering"], { multiple: true }),
  sel("titel", "SelectorLink", ["product"]),
  sel("foto", "SelectorImage", ["product"]),
  sel("specs", "SelectorTable", ["titel"], {
    columns: [
      { header: "Naam", name: "naam", extract: true },
      { header: "Code", name: "code", extract: false },
    ],
  }),
  sel("kop", "SelectorText", [ROOT]),
];

describe("sitemap", () => {
  it("kolommen zoals WebScraper.io", () => {
    expect(columnsOf(SITEMAP[2])).toEqual(["titel", "titel-href"]);
    expect(columnsOf(SITEMAP[3])).toEqual(["foto-src"]);
    expect(columnsOf(SITEMAP[0])).toEqual([]);
    expect(sitemapColumns(SITEMAP)).toEqual(["titel", "titel-href", "foto-src", "naam", "kop"]);
  });

  it("boom: elke selector onder zijn eerste ouder, met de andere ouders erbij", () => {
    expect(tree(SITEMAP).map((n) => [n.sel.id, n.depth, n.also])).toEqual([
      ["paginering", 0, ["paginering"]],
      ["product", 1, []],
      ["titel", 2, []],
      ["specs", 3, []],
      ["foto", 2, []],
      ["kop", 0, []],
    ]);
    // Een kring zonder weg naar _root verdwijnt niet
    const loose = [sel("a", "SelectorElement", ["b"]), sel("b", "SelectorElement", ["a"])];
    expect(tree(loose).map((n) => n.sel.id)).toEqual(["a", "b"]);
  });

  it("ouders: geen kring van elementen, zichzelf alleen bij wie pagina's opent", () => {
    const list = [...SITEMAP, sel("blok", "SelectorElement", ["product"])];
    expect(parentOptions(list, list[1])).toEqual([ROOT, "paginering", "titel"]);
    expect(parentOptions(list, list[0])).toEqual([ROOT, "paginering", "product", "titel", "blok"]);
    expect(pageParents(list)).toEqual([ROOT, "paginering", "titel"]);
  });

  it("nieuwe selectors, namen en soorten", () => {
    expect(newSelector("SelectorElement", "items", ROOT)).toEqual({ id: "items", type: "SelectorElement", parentSelectors: [ROOT], selector: "", multiple: true });
    expect(newSelector("SelectorPagination", "pagina", ROOT)).toMatchObject({ parentSelectors: [ROOT, "pagina"], paginationType: "auto" });
    expect(withType(sel("t", "SelectorText", [ROOT]), "SelectorTable")).toMatchObject({ columns: [], tableHeaderRowSelector: "thead tr", tableDataRowSelector: "tbody tr" });
    expect(uniqueId("titel", SITEMAP)).toBe("titel-2");
    expect(uniqueId("_root", [])).toBe("root");
    expect(idProblem(" ", SITEMAP)).toBe("idEmpty");
    expect(idProblem("_x", SITEMAP)).toBe("idUnderscore");
    expect(idProblem("Titel", SITEMAP)).toBe("idTaken");
    expect(idProblem("titel", SITEMAP, SITEMAP[2])).toBeNull();
  });

  it("hernoemen past de ouders aan; weghalen neemt wat eronder hangt mee", () => {
    const renamed = replaceSelector(SITEMAP, SITEMAP[2], { ...SITEMAP[2], id: "naam" });
    expect(renamed[4].parentSelectors).toEqual(["naam"]);
    const gone = removeSelector(SITEMAP, "product");
    expect(gone.map((s) => s.id)).toEqual(["paginering", "kop"]);
    // Met een tweede ouder blijft een selector staan
    const shared = [...SITEMAP.slice(0, 5), sel("kop", "SelectorText", [ROOT, "product"])];
    expect(removeSelector(shared, "product").find((s) => s.id === "kop")?.parentSelectors).toEqual([ROOT]);
  });

  it("een sitemap van WebScraper.io lezen en schrijven", () => {
    const text = JSON.stringify({ _id: "winkel", startUrl: "https://x.test/[1-3]", selectors: [{ id: "a", type: "SelectorText", parentSelectors: ["_root"], selector: "h1" }, "kapot"] });
    expect(parseSitemap(text)).toEqual({
      _id: "winkel",
      startUrl: ["https://x.test/[1-3]"],
      selectors: [{ id: "a", type: "SelectorText", parentSelectors: [ROOT], selector: "h1", multiple: false }],
    });
    expect(parseSitemap("{")).toBeNull();
    expect(parseSitemap(JSON.stringify({ jobs: [] }))).toBeNull();
    expect(slug("Mijn Fietsen!")).toBe("mijn-fietsen");
    expect(toSitemap("", ["https://x.test"], [])).toEqual({ _id: "sitemap", startUrl: ["https://x.test"], selectors: [] });
  });

  it("kolommen uit de koppen van een tabel", () => {
    expect(columnsFrom(["Naam", "Prijs (€)", "Naam", ""])).toEqual([
      { header: "Naam", name: "naam", extract: true },
      { header: "Prijs (€)", name: "prijs", extract: true },
      { header: "Naam", name: "naam-2", extract: true },
      { header: "", name: "kolom-4", extract: true },
    ]);
  });
});
