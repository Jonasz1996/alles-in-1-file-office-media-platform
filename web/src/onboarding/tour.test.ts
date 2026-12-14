import { describe, expect, it } from "vitest";
import { closeTour, makeSampleFolders, openTour, SAMPLE_FOLDERS, subscribeTour, tourOpen } from "./tour";

describe("de rondleiding", () => {
  it("open en dicht, met wie luistert", () => {
    let n = 0;
    const off = subscribeTour(() => n++);
    openTour();
    expect(tourOpen()).toBe(true);
    closeTour();
    expect(tourOpen()).toBe(false);
    off();
    openTour();
    expect(n).toBe(2);
    closeTour();
  });

  it("voorbeeldmappen: een bestaande naam overslaan, een andere fout doorgeven", async () => {
    const taken = new Error("taken");
    const made = await makeSampleFolders(
      async (name) => {
        if (name === "Muziek") throw taken;
        return name;
      },
      (e) => e === taken,
    );
    expect(made).toEqual(SAMPLE_FOLDERS.filter((n) => n !== "Muziek"));
    await expect(
      makeSampleFolders(
        async () => {
          throw new Error("stuk");
        },
        () => false,
      ),
    ).rejects.toThrow("stuk");
  });
});
