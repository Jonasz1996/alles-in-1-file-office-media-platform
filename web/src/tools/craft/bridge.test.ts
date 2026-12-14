import { describe, expect, it, vi } from "vitest";
import { CraftTarget, parseCraft } from "./bridge";

describe("de bridge van de editors (?host=parent)", () => {
  it("leest alleen berichten met het eigen voorvoegsel", () => {
    expect(parseCraft("wordcraft", { type: "wordcraft:ready" })).toEqual({ kind: "ready" });
    expect(parseCraft("wordcraft", { type: "gridcraft:ready" })).toBeNull();
    expect(parseCraft("wordcraft", { type: "wordcraft:dirty", dirty: true })).toEqual({ kind: "dirty", dirty: true });
    const bytes = new ArrayBuffer(2);
    expect(parseCraft("gridcraft", { type: "gridcraft:save", name: "../a/Begroting.xlsx", bytes })).toEqual({
      kind: "save",
      name: "Begroting.xlsx",
      saveAs: false,
      bytes,
    });
    expect(parseCraft("gridcraft", { type: "gridcraft:save", name: "x", bytes: "nee" })).toBeNull();
    expect(parseCraft("pdfcraft", null)).toBeNull();
  });

  it("overschrijft alleen het eigen bestand; exports worden nieuwe bestanden", async () => {
    const deps = {
      overwrite: vi.fn(async () => "e2"),
      create: vi.fn(async (_folder: string, name: string) => ({ id: `n-${name}`, name })),
    };
    const target = new CraftTarget("map", { id: "d", name: "Brief.docx", etag: "e1" });
    const bytes = new ArrayBuffer(1);
    expect(await target.save({ name: "Brief.docx", saveAs: false, bytes }, deps)).toEqual({ id: "d", name: "Brief.docx", etag: "e2" });
    expect(deps.overwrite).toHaveBeenCalledTimes(1);
    await target.save({ name: "Brief.pdf", saveAs: false, bytes }, deps);
    expect(deps.create).toHaveBeenLastCalledWith("map", "Brief.pdf", expect.any(Blob));
    // Opslaan als: het nieuwe bestand is voortaan het eigen bestand
    await target.save({ name: "Brief v2.docx", saveAs: true, bytes }, deps);
    expect(target.doc?.name).toBe("Brief v2.docx");
  });
});
