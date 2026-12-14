import { describe, expect, it } from "vitest";
import type { Values } from "./api";
import {
  addRows,
  bookmarklet,
  cleanName,
  colsOf,
  delayMs,
  fieldsOf,
  incoming,
  matrix,
  pageUrlIn,
  rowKey,
  safeCell,
  specOf,
  toCsv,
  toJson,
  toTsv,
  visible,
} from "./instant";

const cols = colsOf([
  { name: "titel", selector: "> h2", attr: "text" },
  { name: "titel link", selector: "> a", attr: "href" },
  { name: "prijs", selector: "> span.prijs", attr: "text" },
  { name: "foto", selector: "> img", attr: "src" },
]);

describe("snel scrapen", () => {
  it("maakt unieke, geldige kolomnamen en laat weggehaalde kolommen weg", () => {
    const edited = cols.map((c, i) => (i === 1 ? { ...c, label: "Titel" } : i === 2 ? { ...c, label: "  _ " } : i === 3 ? { ...c, hidden: true } : c));
    expect(visible(edited).map((c) => c.name)).toEqual(["titel", "Titel 2", "prijs"]);
    expect(cleanName("__geheim\tveld", "x")).toBe("geheim veld");
    expect(cleanName("a".repeat(80), "x")).toHaveLength(56);
    // De server krijgt altijd alle kolommen, met hun eigen naam
    expect(specOf(edited).map((c) => c.name)).toEqual(["titel", "titel link", "prijs", "foto"]);
  });

  it("maakt de velden van een opdracht: de eerste link is de sleutel", () => {
    const fields = fieldsOf(visible(cols));
    expect(fields.map((f) => f.key)).toEqual([false, true, false, false]);
    expect(fields[1]).toEqual({ name: "titel link", selector: "> a", attr: "href", regex: "", all: false, key: true });
  });

  it("slaat dubbele rijen over", () => {
    const seen = new Set([rowKey({ titel: "Fiets" }, cols)]);
    const rows = [{ titel: "Fiets" }, { titel: "Step" }, { titel: "Step" }];
    expect(addRows(seen, rows, cols, true)).toEqual([{ titel: "Step" }]);
    expect(addRows(new Set(), rows, cols, false)).toHaveLength(3);
  });

  it("exporteert CSV voor Excel, TSV, JSON en de cellen voor xlsx", () => {
    const named = visible(cols.slice(0, 3));
    const rows: Values[] = [
      { titel: "Fiets; rood", "titel link": "https://x.test/1", prijs: "€ 199" },
      { titel: '=HYPERLINK("x")', prijs: ["1", "2"] },
    ];
    const csv = toCsv(named, rows);
    expect(csv.startsWith("﻿titel;titel link;prijs\r\n")).toBe(true);
    expect(csv).toContain('"Fiets; rood";https://x.test/1;€ 199\r\n');
    expect(csv).toContain(`"'=HYPERLINK(""x"")";;1 | 2\r\n`);
    expect(toTsv(named, [{ titel: "a\tb\nc" }])).toBe("titel\ttitel link\tprijs\na b c\t\t");
    expect(JSON.parse(toJson(named, rows))[1]).toEqual({ titel: '=HYPERLINK("x")', "titel link": "", prijs: ["1", "2"] });
    expect(matrix(named, rows)[1]).toEqual(['=HYPERLINK("x")', "", "1 | 2"]);
  });

  it("maakt formules onschadelijk, maar laat getallen staan", () => {
    expect(safeCell("=1+1")).toBe("'=1+1");
    expect(safeCell("@SUM(A1)")).toBe("'@SUM(A1)");
    expect(safeCell("-12,50")).toBe("-12,50");
    expect(safeCell("+32 470 12 34 56")).toBe("+32 470 12 34 56");
    expect(safeCell("- kapot")).toBe("'- kapot");
    expect(safeCell("Fiets")).toBe("Fiets");
  });

  it("wacht een willekeurige tijd tussen min en max", () => {
    expect(delayMs(1, 3, () => 0)).toBe(1000);
    expect(delayMs(1, 3, () => 1)).toBe(3000);
    expect(delayMs(5, 2, () => 0.5)).toBe(2000);
  });

  it("vindt het adres in een bewaarde pagina", () => {
    expect(pageUrlIn('<link rel="canonical" href="https://shop.test/lijst">')).toBe("https://shop.test/lijst");
    expect(pageUrlIn('<meta property="og:url" content="https://shop.test/p">')).toBe("https://shop.test/p");
    expect(pageUrlIn('<link rel="canonical" href="/relatief">')).toBeNull();
  });

  it("neemt alleen een echte pagina aan van de bladwijzer", () => {
    expect(incoming({ type: "webscraper-page", url: "https://shop.test/", title: "Shop", html: "<p>x</p>" })).toEqual({
      url: "https://shop.test/",
      title: "Shop",
      html: "<p>x</p>",
    });
    expect(incoming({ type: "webscraper-page", url: "javascript:alert(1)", html: "" })).toBeNull();
    expect(incoming({ type: "iets", url: "https://shop.test/", html: "" })).toBeNull();
    expect(incoming("tekst")).toBeNull();
  });

  it("maakt een bladwijzer die alleen naar dit platform stuurt", () => {
    const link = bookmarklet("https://media.voorbeeld.test");
    expect(link.startsWith("javascript:")).toBe(true);
    const code = decodeURIComponent(link.slice("javascript:".length));
    expect(code).toContain('const o="https://media.voorbeeld.test"');
    expect(code).toContain('window.open(o+"/webscraper/snel?van=bladwijzer","webscraper-snel")');
    expect(code).toContain("e.source===w&&e.origin===o");
    expect(code).toContain("w.postMessage(m,o)");
    // Geldig JavaScript
    expect(() => new Function(code)).not.toThrow();
  });
});
