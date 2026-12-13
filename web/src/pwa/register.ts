// De service worker registreren (P1) en melden dat er een nieuwe versie klaarstaat.
//
// - Alleen in een productiebuild, als de browser het kan en in een secure context (het
//   https-domein of localhost, B28).
// - Pas na load, nadat de pagina zichtbaar klaar is (een eigen meetpunt app:ready:<pagina>, of
//   5 s na load) en in een rustig moment (requestIdleCallback, hooguit 2 s): de worker haalt
//   bij het installeren de schil op en mag niet met de eerste weergave concurreren.
// - Een nieuwe versie wacht tot de gebruiker "Vernieuwen" kiest (applyUpdate), of tot er een
//   goed moment is: een andere pagina of even niets doen, en niets dat openstaat (autoUpdate.ts,
//   Jonas 8-12). Nam een ander tabblad de nieuwe versie al, dan herlaadt "Vernieuwen" gewoon.
//   Wisselt de browser niet meteen naar de nieuwe worker, dan nooit herladen terwijl hij nog
//   wisselt: eerst uitschrijven (switchVersion in autoUpdate.ts).
// - Een build met VITE_SW=off schrijft elke worker uit en gooit de caches weg (de noodknop).

const SW_URL = "/sw.js";
const READY_PREFIX = "app:ready:";
/** Zonder eigen meetpunt van de pagina (alleen "route" van de schil): zo lang na load. */
const READY_FALLBACK_MS = 5000;
const UPDATE_EVERY_MS = 60 * 60 * 1000;

let waiting: ServiceWorker | null = null;
const listeners = new Set<() => void>();

/** De workers die de controle bij het openen van de pagina vond: een uitrol terwijl de pagina
 * dicht was. Die neemt de app meteen en zonder melding, als er niets openstaat (webcheck 14/12:
 * "Nieuwe versie beschikbaar" direct na het openen, en even later herlaadde de pagina vanzelf).
 * Een versie die later komt (de pagina stond open), krijgt de melding zoals altijd. */
const atStart = new WeakSet<ServiceWorker>();
let starting = false;
/** De stille wissel loopt: geen melding tonen. */
let silent = false;

function setWaiting(w: ServiceWorker | null): void {
  if (waiting === w) return;
  waiting = w;
  if (w && atStart.has(w)) {
    void import("./autoUpdate").then(
      (m) => {
        if (!m.somethingOpen()) {
          silent = true;
          applyUpdate();
        }
        else for (const l of listeners) l();
        m.startAutoUpdate(updateReady, applyUpdate);
      },
      () => {
        for (const l of listeners) l();
      },
    );
    return;
  }
  for (const l of listeners) l();
  // Vanzelf laden zodra er niets openstaat (eigen chunk, pas nu nodig)
  if (w)
    void import("./autoUpdate").then(
      (m) => m.startAutoUpdate(updateReady, applyUpdate),
      () => undefined,
    );
}

/** Staat er een nieuwe versie klaar? */
export function updateReady(): boolean {
  return waiting !== null && !silent;
}

/** Melding als updateReady() verandert (voor useSyncExternalStore). */
export function subscribeUpdate(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

let reloading = false;
let switching = false;

function reload(): void {
  if (reloading) return;
  reloading = true;
  window.location.reload();
}

/** De nieuwe versie nemen: naar de wachtende worker wisselen en herladen (switchVersion in
 * autoUpdate.ts, dat chunk is er al zodra er een versie wacht). Bedient hij de pagina al (een
 * ander tabblad koos "Vernieuwen"), dan meteen herladen: anders komt er nooit meer een
 * controllerchange en bleef de melding staan. */
export function applyUpdate(): void {
  const w = waiting;
  const sw = "serviceWorker" in navigator ? navigator.serviceWorker : null;
  if (!w || !sw || sw.controller === w || w.state === "activated" || w.state === "redundant") {
    reload();
    return;
  }
  if (switching) return;
  switching = true;
  void import("./autoUpdate").then((m) => m.takeUpdate(w, reload)).catch(reload);
}

function afterLoad(): Promise<void> {
  if (document.readyState === "complete") return Promise.resolve();
  return new Promise((resolve) => window.addEventListener("load", () => resolve(), { once: true }));
}

/** Een meetpunt van een pagina zelf (niet alleen de schil, "route"). */
function pageReady(): boolean {
  return performance
    .getEntriesByType("mark")
    .some((m) => m.name.startsWith(READY_PREFIX) && m.name !== `${READY_PREFIX}route`);
}

function afterPageReady(): Promise<void> {
  if (pageReady() || typeof PerformanceObserver === "undefined") return Promise.resolve();
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      observer.disconnect();
      clearTimeout(timer);
      resolve();
    };
    const observer = new PerformanceObserver(() => {
      if (pageReady()) finish();
    });
    try {
      observer.observe({ type: "mark", buffered: true });
    } catch {
      /* geen PerformanceObserver voor marks: dan alleen de wachttijd */
    }
    const timer = setTimeout(finish, READY_FALLBACK_MS);
  });
}

function idle(): Promise<void> {
  return new Promise((resolve) => {
    if (typeof requestIdleCallback === "function") requestIdleCallback(() => resolve(), { timeout: 2000 });
    else setTimeout(resolve, 200);
  });
}

function watch(reg: ServiceWorkerRegistration): void {
  const sw = navigator.serviceWorker;
  const track = (w: ServiceWorker | null) => {
    if (!w) return;
    if (starting) atStart.add(w);
    const check = () => {
      // Alleen een update als er al een worker de pagina bedient; de eerste installatie niet
      if (w.state === "installed" && sw.controller) setWaiting(w);
      if (w.state === "redundant" && waiting === w) setWaiting(null);
    };
    w.addEventListener("statechange", check);
    check();
  };
  track(reg.waiting);
  track(reg.installing);
  reg.addEventListener("updatefound", () => track(reg.installing));
  // Een ander tabblad nam de nieuwe versie (zijn "Vernieuwen"): deze pagina draait nog de oude
  // code en mist straks chunks die er niet meer zijn. Dan ook hier: melden en vanzelf herladen.
  // Zonder worker vooraf is het de eerste installatie (clients.claim), geen nieuwe versie.
  const had = sw.controller !== null;
  sw.addEventListener("controllerchange", () => {
    if (!had || reloading) return;
    setWaiting(sw.controller ?? waiting);
  });
  const update = () => {
    reg.update().catch(() => undefined); // offline of de server is weg: later opnieuw
  };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") update();
  });
  setInterval(update, UPDATE_EVERY_MS);
}

/** De noodknop: alle workers uitschrijven en hun caches weg. */
async function unregisterAll(): Promise<void> {
  const regs = await navigator.serviceWorker.getRegistrations();
  await Promise.all(regs.map((r) => r.unregister()));
  if (typeof caches !== "undefined") {
    for (const name of await caches.keys()) if (name.startsWith("platform-")) await caches.delete(name);
  }
}

export function registerServiceWorker(): void {
  if (!import.meta.env.PROD || typeof window === "undefined") return;
  if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
  if (import.meta.env.VITE_SW === "off") {
    void afterLoad()
      .then(unregisterAll)
      .catch(() => undefined);
    return;
  }
  void (async () => {
    await afterLoad();
    await afterPageReady();
    await idle();
    const reg = await navigator.serviceWorker.register(SW_URL, { scope: "/" });
    // De eerste controle: wat die vindt, kwam terwijl de pagina dicht was (atStart)
    starting = true;
    watch(reg);
    await reg.update().catch(() => undefined);
    starting = false;
  })().catch(() => undefined); // geen worker: de app werkt gewoon, alleen niet offline
}
