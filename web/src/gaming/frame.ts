// Moonlight Web ingebed in de tab Gaming (plugin gaming, docs/gaming.md; Jonas 8-12)
import { mixedContent } from "../inbedden/embed";

/** Wat Moonlight Web in het kader mag: volledig scherm, de muis vastzetten, de indeling van het
 * toetsenbord lezen, controllers, meteen afspelen en (als je dat in Moonlight Web aanzet) de
 * microfoon. */
export const ALLOW = "fullscreen; pointer-lock; keyboard-map; gamepad; autoplay; microphone";

/** Moonlight Web draait in zijn eigen origin (scripts, eigen opslag en login, formulieren), mag
 * de muis vastzetten en het scherm van een telefoon draaien, maar nooit het tabblad van media
 * wegnavigeren. Pop-ups mogen: zonder de aanvulling van het platform (infra/gaming/platform)
 * opent Moonlight Web een spel in een nieuw tabblad. */
export const SANDBOX =
  "allow-scripts allow-same-origin allow-forms allow-pointer-lock allow-orientation-lock allow-popups allow-popups-to-escape-sandbox allow-modals";

/** Schema en "site" van een adres, of null. Zonder de publieke suffixlijst: een IP-adres of een
 * naam zonder punt is zijn eigen site, anders de laatste twee delen van de naam (zoals de browser
 * voor een domein onder een gewone topdomeinnaam als .be of .org). */
function siteOf(url: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
  const host = parsed.hostname.toLowerCase().replace(/\.$/, "");
  if (!host) return null;
  const ip = /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.startsWith("[");
  const site = ip || !host.includes(".") ? host : host.split(".").slice(-2).join(".");
  return `${parsed.protocol}//${site}`;
}

/** Liggen twee adressen op dezelfde site (zelfde schema en domein; de poort telt niet)? */
export function sameSite(a: string, b: string): boolean {
  const left = siteOf(a);
  return left !== null && left === siteOf(b);
}

/** Kan media Moonlight Web op deze pagina inbedden?
 * - "frame": ja;
 * - "mixed": een http-adres in een https-pagina, dat blokkeert de browser;
 * - "site": een andere site dan media. Moonlight Web bewaart zijn login in een cookie met
 *   SameSite=Strict: in een kader op een andere site stuurt of bewaart de browser die niet, dus
 *   inloggen lukt er nooit. */
export function embedMode(url: string, page: string = window.location.href): "frame" | "mixed" | "site" {
  if (mixedContent(url, new URL(page).protocol)) return "mixed";
  return sameSite(url, page) ? "frame" : "site";
}

export type FrameMessage = { kind: "hello"; page: string } | { kind: "lock"; keys?: string[] };

/** Een bericht uit het kader: de aanvulling van het platform die zegt dat ze er is ("hello", met
 * de pagina), of Moonlight Web dat in volledig scherm het toetsenbord wil vastzetten (Esc,
 * Alt+Tab naar het spel; kan alleen het bovenste venster). Iets anders: null. */
export function frameMessage(data: unknown): FrameMessage | null {
  if (typeof data !== "object" || data === null) return null;
  const msg = data as { type?: unknown; page?: unknown; keys?: unknown };
  if (msg.type === "platform-moonlight") {
    return { kind: "hello", page: typeof msg.page === "string" ? msg.page : "" };
  }
  if (msg.type === "REQUEST_KEYBOARD_LOCK") {
    if (!Array.isArray(msg.keys)) return { kind: "lock" };
    return { kind: "lock", keys: msg.keys.filter((k): k is string => typeof k === "string").slice(0, 200) };
  }
  return null;
}

interface KeyboardLock {
  lock?(keys?: string[]): Promise<void>;
  unlock?(): void;
}

/** Keyboard Lock van de browser (Chromium; elders undefined). */
export function keyboardLock(): KeyboardLock | undefined {
  return (navigator as Navigator & { keyboard?: KeyboardLock }).keyboard;
}
