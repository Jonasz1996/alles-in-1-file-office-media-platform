// "Scherm meesturen" (Jonas 8-12: "optie om screenshot mee te sturen die automatisch fullscreen
// is binnen media project"): bij elke vraag vanzelf een schermafbeelding van het tabblad van het
// platform, voor een model dat kan zien (Qwen 3.5 9B). Een webpagina mag het scherm alleen zien
// als de gebruiker het deelt: de browser vraagt één keer "dit tabblad delen" (getDisplayMedia,
// alleen dit tabblad, geen ander venster of scherm), daarna houden we de stroom open tot de
// gebruiker het uitzet of het delen in de browser stopt. Het paneel van de assistent verdwijnt
// even tijdens de opname, zodat de hele pagina erop staat.
//
// Alleen op een computer: telefoonbrowsers en de app kunnen geen tabblad delen.

const FRAME_PX = 1280;
const KEY = "assistent:scherm";

let stream: MediaStream | null = null;
let video: HTMLVideoElement | null = null;
const listeners = new Set<() => void>();

function changed(): void {
  for (const l of [...listeners]) l();
}

/** Luisteren naar starten en stoppen (ook als de gebruiker het delen in de browser stopt). */
export function onSharing(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Kan deze browser een tabblad delen? */
export function canShare(): boolean {
  return typeof navigator !== "undefined" && typeof navigator.mediaDevices?.getDisplayMedia === "function";
}

export function sharing(): boolean {
  return !!stream?.active;
}

export class ShareError extends Error {
  constructor(readonly code: "denied" | "surface") {
    super(code);
  }
}

/** Het tabblad delen (de browser vraagt het; roep dit aan vanuit een klik of toets). */
export async function startSharing(): Promise<void> {
  if (sharing()) return;
  let s: MediaStream;
  try {
    // preferCurrentTab en co. staan (nog) niet in de typen van TypeScript
    s = await navigator.mediaDevices.getDisplayMedia({
      // Hoogstens 10 beelden per seconde en niet groter dan wat we meesturen: weinig werk, ook
      // als er een video speelt (op een stilstaande pagina maakt de browser geen beelden)
      video: {
        displaySurface: "browser",
        frameRate: { max: 10 },
        width: { max: FRAME_PX },
        height: { max: FRAME_PX },
      },
      audio: false,
      preferCurrentTab: true,
      selfBrowserSurface: "include",
      surfaceSwitching: "exclude",
      monitorTypeSurfaces: "exclude",
    } as DisplayMediaStreamOptions);
  } catch {
    throw new ShareError("denied");
  }
  const track = s.getVideoTracks()[0];
  // Alleen een tabblad (van het platform), nooit een venster of het hele scherm
  if (!track || track.getSettings().displaySurface !== "browser") {
    for (const t of s.getTracks()) t.stop();
    throw new ShareError("surface");
  }
  track.addEventListener("ended", stopSharing);
  const v = document.createElement("video");
  v.muted = true;
  v.playsInline = true;
  v.srcObject = s;
  stream = s;
  video = v;
  try {
    await v.play();
  } catch {
    /* zonder afspelen geen beeld: screenshot() geeft dan null */
  }
  changed();
}

export function stopSharing(): void {
  if (!stream && !video) return;
  for (const t of stream?.getTracks() ?? []) t.stop();
  if (video) video.srcObject = null;
  stream = null;
  video = null;
  changed();
}

type FrameInfo = { captureTime?: number };
type FrameVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (cb: (now: number, info: FrameInfo) => void) => number;
};
type Grabber = { grabFrame(): Promise<ImageBitmap> };
type GrabberClass = new (track: MediaStreamTrack) => Grabber;

/** Wacht tot de browser getekend heeft wat we net veranderden (twee animatiebeelden; met een grens
 * voor een tabblad op de achtergrond, waar die niet komen). */
function painted(): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, 150);
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        clearTimeout(timer);
        resolve();
      }),
    );
  });
}

/** Wacht tot de video een beeld toont dat opgenomen is na het verbergen van het paneel. De browser
 * maakt alleen een beeld als de pagina verandert, en een beeld van net daarvoor kan nog onderweg
 * zijn: we vragen er zelf een (grabFrame, Chrome en Edge) en nemen het eerste met een opnametijd
 * van daarna; zonder opnametijd het tweede nieuwe. Hoogstens 1,5 s. */
async function freshFrame(v: HTMLVideoElement, track: MediaStreamTrack): Promise<void> {
  await painted();
  const after = performance.now();
  await new Promise<void>((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(finish, 1500);
    const fv = v as FrameVideo;
    if (fv.requestVideoFrameCallback) {
      let seen = 0;
      const next = () =>
        fv.requestVideoFrameCallback?.((_, info) => {
          if (done) return;
          seen += 1;
          if (info.captureTime !== undefined ? info.captureTime >= after : seen >= 2) finish();
          else next();
        });
      next();
    }
    const Capture = (window as unknown as { ImageCapture?: GrabberClass }).ImageCapture;
    if (Capture) {
      try {
        new Capture(track)
          .grabFrame()
          .then((b) => b.close())
          .catch(() => undefined);
      } catch {
        /* geen extra beeld: dan het volgende dat vanzelf komt */
      }
    }
  });
}

/** Een schermafbeelding van het gedeelde tabblad als JPEG (data-URL, hoogstens 1280 px), of
 * null. hide() verbergt wat er niet op hoort (het paneel) en geeft terug hoe het terug moet. */
export async function screenshot(hide: () => () => void): Promise<string | null> {
  const v = video;
  const track = stream?.getVideoTracks()[0];
  if (!v || !track || !sharing()) return null;
  const restore = hide();
  try {
    await freshFrame(v, track);
    if (!v.videoWidth) return null;
    const scale = Math.min(1, FRAME_PX / Math.max(v.videoWidth, v.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(v.videoWidth * scale);
    canvas.height = Math.round(v.videoHeight * scale);
    const g = canvas.getContext("2d");
    if (!g) return null;
    g.drawImage(v, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.8);
  } finally {
    restore();
  }
}

/** Staat "Scherm meesturen" aan (onthouden op dit apparaat; het delen zelf niet). */
export function screenPref(): boolean {
  try {
    return localStorage.getItem(KEY) === "aan";
  } catch {
    return false;
  }
}

export function setScreenPref(on: boolean): void {
  try {
    if (on) localStorage.setItem(KEY, "aan");
    else localStorage.removeItem(KEY);
  } catch {
    /* niet bewaard */
  }
}
