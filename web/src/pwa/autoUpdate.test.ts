import { describe, expect, it } from "vitest";
import { IDLE_MS, mayReload, SWITCH_MS, type SwitchEnv, somethingOpen, switchVersion } from "./autoUpdate";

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

/** Een wachtende worker; changeTo: de staat die hij krijgt zodra "skip-waiting" binnenkomt. */
function fakeWorker(changeTo?: ServiceWorkerState): ServiceWorker {
  const w = {
    state: "installed" as ServiceWorkerState,
    posted: [] as unknown[],
    postMessage(message: unknown) {
      this.posted.push(message);
      if (changeTo) this.state = changeTo;
    },
  };
  return w as unknown as ServiceWorker;
}

function fakeEnv(o: { waiting?: boolean; unregisterFails?: boolean; switchNow?: boolean } = {}) {
  const log: string[] = [];
  let onChange: (() => void) | null = null;
  const reg = {
    waiting: o.waiting === false ? null : {},
    unregister: () => {
      log.push("uitschrijven");
      return o.unregisterFails ? Promise.reject(new Error("weg")) : Promise.resolve(true);
    },
  } as unknown as ServiceWorkerRegistration;
  const env: SwitchEnv = {
    registration: () => Promise.resolve(reg),
    onControllerChange: (cb) => {
      onChange = cb;
    },
    reload: () => log.push("herladen"),
    wait: (ms) => {
      log.push(`wachten ${ms}`);
      // De browser wisselt meteen: controllerchange komt tijdens het wachten
      if (o.switchNow) onChange?.();
      return Promise.resolve();
    },
  };
  return { env, log };
}

describe("naar een nieuwe versie wisselen", () => {
  it("wisselt de browser meteen, dan herladen zonder uitschrijven", async () => {
    const w = fakeWorker("activating");
    const { env, log } = fakeEnv({ switchNow: true });
    await switchVersion(w, env);
    expect((w as unknown as { posted: unknown[] }).posted).toEqual([{ type: "skip-waiting" }]);
    expect(log).toEqual([`wachten ${SWITCH_MS}`, "herladen", "herladen"]);
  });

  it("begint het wisselen niet (de oude worker is bezig), dan eerst uitschrijven", async () => {
    const { env, log } = fakeEnv();
    await switchVersion(fakeWorker(), env);
    // Herladen voor het uitschrijven zou bij de oude worker terechtkomen en blijven hangen
    expect(log).toEqual([`wachten ${SWITCH_MS}`, "uitschrijven", "herladen"]);
  });

  it("lukt uitschrijven niet, dan toch herladen", async () => {
    const { env, log } = fakeEnv({ unregisterFails: true });
    await switchVersion(fakeWorker(), env);
    expect(log).toEqual([`wachten ${SWITCH_MS}`, "uitschrijven", "herladen"]);
  });

  it("niets meer dat wacht (een ander tabblad wisselde al), dan gewoon herladen", async () => {
    const { env, log } = fakeEnv({ waiting: false });
    await switchVersion(fakeWorker(), env);
    expect(log).toEqual([`wachten ${SWITCH_MS}`, "herladen"]);
  });
});
