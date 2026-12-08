import { describe, expect, it } from "vitest";
import { IDLE_MS, mayReload, somethingOpen } from "./autoUpdate";

/** Een document met alleen wat somethingOpen gebruikt. */
function fakeDoc(o: { open?: string[]; playing?: boolean; typing?: boolean } = {}): Document {
  return {
    querySelector: (sel: string) => (o.open?.some((s) => sel.includes(s)) ? {} : null),
    querySelectorAll: () => (o.playing === undefined ? [] : [{ paused: !o.playing, ended: false }]),
    activeElement: o.typing ? { isContentEditable: false, matches: () => true } : null,
  } as unknown as Document;
}

describe("vanzelf een nieuwe versie laden", () => {
  it("niet terwijl er iets openstaat of iets zou verloren gaan", () => {
    const win = new EventTarget() as unknown as Window;
    expect(somethingOpen(fakeDoc(), win)).toBe(false);
    expect(somethingOpen(fakeDoc({ open: ["dialog[open]"] }), win)).toBe(true);
    expect(somethingOpen(fakeDoc({ open: ["iframe"] }), win)).toBe(true);
    expect(somethingOpen(fakeDoc({ playing: true }), win)).toBe(true);
    expect(somethingOpen(fakeDoc({ playing: false }), win)).toBe(false);
    expect(somethingOpen(fakeDoc({ typing: true }), win)).toBe(true);
    // Een bewerker met wijzigingen of een upload: die zeggen het zelf bij beforeunload
    const busy = new EventTarget();
    busy.addEventListener("beforeunload", (e) => e.preventDefault());
    expect(somethingOpen(fakeDoc(), busy as unknown as Window)).toBe(true);
  });

  it("pas als je even niets doet, of het tabblad op de achtergrond staat", () => {
    const open = () => false;
    expect(mayReload({ now: 10_000, lastInput: 9_000, hidden: false, open })).toBe(false);
    expect(mayReload({ now: 10_000 + IDLE_MS, lastInput: 9_000, hidden: false, open })).toBe(true);
    expect(mayReload({ now: 10_000, lastInput: 9_000, hidden: true, open })).toBe(true);
    expect(mayReload({ now: 10_000, lastInput: 0, hidden: true, open: () => true })).toBe(false);
  });
});
