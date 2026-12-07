import { describe, expect, it } from "vitest";
import { CRAFTS, type CraftState, toInstall } from "./CraftsPage";

const state = (id: string, o: Partial<CraftState> = {}): CraftState => ({
  id, installed: false, enabled: false, active: false, state: "ok", error: null, size: 1, progress: null, ...o,
});

describe("crafts", () => {
  it("elke editor-plugin staat erin", () => {
    const ids = CRAFTS.map((d) => d.plugin);
    expect(ids).toContain("doc-edit");
    expect(ids).toContain("video-edit");
    expect(ids).toContain("diagrammen"); // zelf gebouwd, geen download (docs/diagrammen.md)
    expect(ids.length).toBe(16);
  });
  it("alles installeren slaat over wat er al is of bezig is", () => {
    const out = toInstall([
      state("doc-edit"),
      state("video-edit", { installed: true }),
      state("pdf-edit", { state: "installing" }),
      state("sheet-edit", { state: "error", error: "sha256" }),
    ]);
    expect(out).toEqual(["video-edit", "doc-edit", "sheet-edit"].filter((id) => id !== "video-edit"));
  });
});
