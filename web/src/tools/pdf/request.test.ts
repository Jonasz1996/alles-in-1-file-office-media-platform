import { describe, expect, it } from "vitest";
import { defaults, parseToc, request, tocToText } from "./PdfTool";

describe("PDF-verzoek: boekje, 6/9 per vel, aanvullen (ronde 17)", () => {
  it("boekje alleen bij 2 per vel", () => {
    const o = { ...defaults("nup"), booklet: true };
    expect(request("nup", o).opts).toEqual({ n: 2, size: "a4", booklet: true });
    expect(request("nup", { ...o, perSheet: 9 }).opts).toEqual({ n: 9, size: "a4" });
  });

  it("aanvullen tot een veelvoud vervangt na welke pagina's", () => {
    const o = defaults("add_blank");
    expect(request("add_blank", o).opts).toEqual({ spec: "", count: o.count });
    expect(request("add_blank", { ...o, toMultiple: 4 }).opts).toEqual({ to_multiple: 4 });
  });
});

describe("bladwijzers als tekst", () => {
  it("heen en terug, met inspringen per niveau", () => {
    const text = tocToText([
      { title: "Inleiding", level: 0, page: 1 },
      { title: "A | B", level: 1, page: 3 },
      { title: "Zonder pagina", level: 0, page: null },
    ]);
    expect(text).toBe("Inleiding | 1\n  A / B | 3");
    expect(parseToc(text)).toEqual([
      { title: "Inleiding", level: 1, page: 1 },
      { title: "A / B", level: 2, page: 3 },
    ]);
    expect(request("bookmarks", { ...defaults("bookmarks"), tocText: text }).opts.toc).toHaveLength(2);
  });
  it("leeg mag, fouten niet", () => {
    expect(parseToc("\n\n")).toEqual([]);
    expect(parseToc("Zonder nummer")).toBeNull();
    expect(parseToc("    Te diep | 1")).toBeNull();
  });
});
