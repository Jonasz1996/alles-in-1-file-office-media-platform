import { describe, expect, it } from "vitest";
import { matchKey } from "./ui/keys";
import { navKeys } from "./navKeys";

describe("sneltoetsen overal (UX 1-12)", () => {
  const user = { guest: false, admin: false, media: true, plugins: new Set(["agenda"]) };

  it("alleen naar wat in je menu staat", () => {
    const to = (w: typeof user) => navKeys(w).map((k) => k.to);
    expect(to(user)).toContain("/agenda");
    expect(to(user)).not.toContain("/beheer");
    expect(to({ ...user, admin: true })).toContain("/beheer");
    expect(to({ ...user, media: false })).not.toContain("/media");
    expect(to({ ...user, guest: true, media: false })).toEqual(["/tools", "/gedeeld", "/account"]);
  });

  it("elke toets één keer, en met Alt+Shift (ook Option+Shift op een Mac)", () => {
    const combos = navKeys({ ...user, admin: true }).map((k) => k.combo);
    expect(new Set(combos).size).toBe(combos.length);
    const ev = { key: "ı", code: "KeyB", ctrlKey: false, metaKey: false, altKey: true, shiftKey: true };
    expect(matchKey(ev, "alt+shift+b", true)).toBe(true);
    expect(matchKey({ ...ev, key: "B" }, "alt+shift+b", false)).toBe(true);
  });
});
