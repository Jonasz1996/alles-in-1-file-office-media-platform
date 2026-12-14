import { describe, expect, it, vi } from "vitest";
import { openWindow, windowFeatures } from "./BrowserPage";

const area = { availWidth: 1920, availHeight: 1040, availLeft: 0, availTop: 0 };

function fakeWindow() {
  return { opener: {} as unknown, moveTo: vi.fn(), resizeTo: vi.fn() };
}

describe("browser", () => {
  it("opent meteen een eigen venster over het hele scherm, zonder opener", () => {
    const w = fakeWindow();
    const open = vi.fn(() => w as unknown as Window);
    expect(openWindow(open, area)).toBe(w);
    expect(open).toHaveBeenCalledWith("about:blank", "platform-browser", "popup=yes,left=0,top=0,width=1920,height=1040");
    expect(w.opener).toBeNull();
    // de buitenmaat: het hele scherm zonder taakbalk
    expect(w.moveTo).toHaveBeenCalledWith(0, 0);
    expect(w.resizeTo).toHaveBeenCalledWith(1920, 1040);
  });

  it("op een tweede scherm links: negatieve plaats; zonder availLeft: 0", () => {
    expect(windowFeatures({ availWidth: 2560.4, availHeight: 1400, availLeft: -2560, availTop: 0 })).toBe(
      "popup=yes,left=-2560,top=0,width=2560,height=1400",
    );
    expect(windowFeatures({ availWidth: 1280, availHeight: 760 })).toBe("popup=yes,left=0,top=0,width=1280,height=760");
  });

  it("een browser die verplaatsen weigert, opent het venster toch", () => {
    const w = fakeWindow();
    w.moveTo.mockImplementation(() => {
      throw new Error("niet toegestaan");
    });
    expect(openWindow(() => w as unknown as Window, area)).toBe(w);
    expect(w.opener).toBeNull();
  });

  it("een tegengehouden venster is null", () => {
    expect(openWindow(() => null, area)).toBeNull();
  });
});
