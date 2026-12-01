import { afterEach, describe, expect, it } from "vitest";
import { pluginOn, resetPlugins, setPlugins } from ".";

describe("plugins in de web-app", () => {
  afterEach(() => resetPlugins());

  it("onbekend telt als uit; daarna wat de server zegt", () => {
    expect(pluginOn("video-edit")).toBe(false);
    setPlugins(["video-edit", "sport"]);
    expect(pluginOn("video-edit")).toBe(true);
    expect(pluginOn("tekenen")).toBe(false);
    setPlugins(["sport"]);
    expect(pluginOn("video-edit")).toBe(false);
  });
});
