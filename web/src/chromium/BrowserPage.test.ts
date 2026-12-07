import { describe, expect, it, vi } from "vitest";
import { openWindow } from "./BrowserPage";

describe("browser", () => {
  it("opent het venster meteen, zonder opener", () => {
    const w = { opener: {} as unknown } as Window;
    const open = vi.fn(() => w);
    expect(openWindow(open)).toBe(w);
    expect(open).toHaveBeenCalledWith("about:blank", "platform-browser");
    expect(w.opener).toBeNull();
  });

  it("een tegengehouden venster is null", () => {
    expect(openWindow(() => null)).toBeNull();
  });
});
