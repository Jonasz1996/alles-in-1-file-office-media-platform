import { describe, expect, it } from "vitest";
import { rows, suggestName } from "./NasShareDialog";

describe("nasshare", () => {
  it("stelt een geldige sharenaam voor", () => {
    expect(suggestName("Mijn films")).toBe("Mijn-films");
    expect(suggestName("  Été & co ")).toMatch(/^[A-Za-z0-9][A-Za-z0-9_.-]*$/);
  });

  it("toont de paden in vaste volgorde, zonder ontbrekende", () => {
    const out = rows({
      paths: { nfs: "nas:/films", smb: "\\\\nas\\films" },
      rights: { smb: "write" },
    });
    expect(out.map((r) => r.proto)).toEqual(["smb", "nfs"]);
    expect(out[1].right).toBe("off");
  });
});
