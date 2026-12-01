import { describe, expect, it } from "vitest";
import { defaults, request } from "./PdfTool";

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
