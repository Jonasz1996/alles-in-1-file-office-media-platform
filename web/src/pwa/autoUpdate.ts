// Een nieuwe versie vanzelf laden als er niets openstaat (Jonas 8-12: de melding "Nieuwe versie
// beschikbaar — Vernieuwen" bleef staan; "herlaad bij een nieuwe versie automatisch als er
// niets openstaat"). Eigen chunk: register.ts laadt dit pas als er een nieuwe versie klaarstaat.
//
// Herladen gebeurt:
// - bij het wisselen van pagina (een ander pad), want dan laadt er toch iets nieuws;
// - of als je even niets doet (IDLE_MS geen muis, toets of aanraking, of het tabblad staat op de
//   achtergrond), elke CHECK_MS opnieuw bekeken;
// en alleen als er niets openstaat (somethingOpen). De melding met "Vernieuwen" blijft er tot dan.
// Het wisselen zelf (ook voor "Vernieuwen") staat hier ook: switchVersion.

/** Iets in een venster, menu of keuzelijst. */
const OPEN =
  "dialog[open], [aria-modal='true'], [role='dialog'], [role='alertdialog'], [role='menu'], [role='listbox']";

/**
 * Zou herladen nu iets wegnemen? Een bewerker met wijzigingen of een upload die loopt (die
 * vragen het zelf bij beforeunload), een venster of menu dat openstaat, een ingebedde app (Office,
 * Home Assistant, games), iets dat speelt (film, muziek, een gesprek), of een veld waarin je typt.
 */
export function somethingOpen(doc: Document = document, win: Window = window): boolean {
  const ask = new Event("beforeunload", { cancelable: true });
  win.dispatchEvent(ask);
  if (ask.defaultPrevented) return true;
  if (doc.querySelector(OPEN)) return true;
  if (doc.querySelector("iframe")) return true;
  for (const media of doc.querySelectorAll<HTMLMediaElement>("video, audio")) {
    if (!media.paused && !media.ended) return true;
  }
  const active = doc.activeElement as HTMLElement | null;
  return !!active && (active.isContentEditable === true || !!active.matches?.("input, textarea, select"));
}

/** Zo lang niets doen (muis, toetsen, aanraken) telt als "even weg". */
export const IDLE_MS = 15_000;
/** Zo vaak kijken of het nu kan. */
export const CHECK_MS = 5_000;

/** Mag het nu vanzelf? (hidden: het tabblad staat op de achtergrond) */
export function mayReload(o: { now: number; lastInput: number; hidden: boolean; open: () => boolean }): boolean {
  if (!o.hidden && o.now - o.lastInput < IDLE_MS) return false;
  return !o.open();
}

let started = false;

/**
 * Start het wachten op een goed moment. pending(): staat er nog een nieuwe versie klaar; apply():
 * de nieuwe versie nemen (herladen).
 */
export function startAutoUpdate(
  pending: () => boolean,
  apply: () => void,
  fresh?: (take: boolean) => void,
): void {
  // fresh: de versie kwam bij het openen van de pagina (webcheck 14/12): meteen nemen als er
  // niets openstaat, anders de melding en verder zoals altijd
  if (fresh) {
    const take = !somethingOpen();
    fresh(take);
    if (take) return;
  }
  if (started || typeof window === "undefined") return;
  started = true;
  let lastInput = Date.now();
  const input = () => {
    lastInput = Date.now();
  };
  for (const type of ["pointerdown", "keydown", "wheel", "touchstart"]) {
    window.addEventListener(type, input, { capture: true, passive: true });
  }
  let path = window.location.pathname;
  let done = false;
  const go = () => {
    if (done) return;
    done = true;
    apply();
  };
  // Een andere pagina (niet alleen een ander ?-deel, zoals de viewer): meteen, als er niets
  // openstaat
  window.addEventListener("popstate", () => {
    const now = window.location.pathname;
    if (now === path) return;
    path = now;
    if (pending() && !somethingOpen()) go();
  });
  const tick = () => {
    if (done || !pending()) return;
    if (mayReload({ now: Date.now(), lastInput, hidden: document.visibilityState === "hidden", open: somethingOpen })) {
      go();
    }
  };
  setInterval(tick, CHECK_MS);
  document.addEventListener("visibilitychange", tick);
}

/** Zo lang mag de browser erover doen om naar de nieuwe worker te wisselen (normaal enkele
 * honderdsten van een seconde); daarna de omweg via uitschrijven. */
export const SWITCH_MS = 1000;

/** Wat switchVersion van de browser gebruikt (in een test na te bootsen). */
export interface SwitchEnv {
  /** De registratie van deze pagina nu. */
  registration(): Promise<ServiceWorkerRegistration | undefined>;
  onControllerChange(cb: () => void): void;
  reload(): void;
  wait(ms: number): Promise<void>;
}

/**
 * Naar de wachtende worker w wisselen en de pagina herladen.
 *
 * Eerst de gewone weg: "skip-waiting", en herladen zodra hij de pagina bedient
 * (controllerchange; het herladen wacht dan zelf tot hij klaar is met activeren). De browser
 * wisselt pas als de oude worker niets meer te doen heeft. Is die nog bezig (de nieuwe pagina laadt
 * net haar chunks via hem, een video speelt, een vraag aan de API), dan begint het wisselen niet.
 * Herladen komt dan bij de oude worker terecht terwijl de browser hem stopt om te wisselen, en de
 * pagina blijft hangen met de melding nog open (Chromium; Jonas 8-12: de melding bleef staan).
 * Daarom na SWITCH_MS de omweg: de registratie uitschrijven, zodat het herladen rechtstreeks naar de
 * server gaat. registerServiceWorker() zet daarna de nieuwe versie, zonder wachten: er is dan geen
 * oude worker meer.
 */
export async function switchVersion(w: ServiceWorker, env: SwitchEnv): Promise<void> {
  env.onControllerChange(env.reload);
  w.postMessage({ type: "skip-waiting" });
  await env.wait(SWITCH_MS);
  if (w.state === "installed") {
    // Het wisselen begon niet. Lukt uitschrijven niet, dan toch herladen.
    const reg = await env.registration().catch(() => undefined);
    if (reg?.waiting) await reg.unregister().catch(() => false);
  }
  env.reload();
}

/** switchVersion met de echte browser. */
export function takeUpdate(w: ServiceWorker, reload: () => void): Promise<void> {
  const sw = navigator.serviceWorker;
  return switchVersion(w, {
    registration: () => sw.getRegistration(),
    onControllerChange: (cb) => sw.addEventListener("controllerchange", cb),
    reload,
    wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  });
}
