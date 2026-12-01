import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetCloud, saveIn } from "./cloud";

function fakeDeps() {
  let n = 0;
  return {
    overwrite: vi.fn(async () => `etag-${++n}`),
    create: vi.fn(async (_folder: string, name: string) => ({ id: `id-${++n}`, name, etag: "e0" })),
  };
}

describe("opslaan in Bestanden", () => {
  beforeEach(() => resetCloud());

  it("de eerste keer een nieuw bestand, daarna een nieuwe versie van hetzelfde", async () => {
    const d = fakeDeps();
    const a = await saveIn("map", "qr.png", new Blob(["1"]), d);
    const b = await saveIn("map", "qr.png", new Blob(["2"]), d);
    expect(d.create).toHaveBeenCalledTimes(1);
    expect(d.overwrite).toHaveBeenCalledTimes(1);
    expect(b.id).toBe(a.id);
  });

  it("een andere map of naam is een nieuw bestand", async () => {
    const d = fakeDeps();
    await saveIn("map", "qr.png", new Blob(["1"]), d);
    await saveIn("andere", "qr.png", new Blob(["1"]), d);
    await saveIn("map", "qr.svg", new Blob(["1"]), d);
    expect(d.create).toHaveBeenCalledTimes(3);
    expect(d.overwrite).not.toHaveBeenCalled();
  });
});
