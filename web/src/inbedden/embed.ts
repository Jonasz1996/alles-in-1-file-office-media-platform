// Hulpjes voor de ingebedde pagina's (plugins home-assistant en homepage, EmbedPage.tsx)

/** Een http-adres in een https-pagina: de browser toont het niet ingebed (gemengde inhoud). */
export function mixedContent(url: string, page: string = window.location.protocol): boolean {
  return page === "https:" && url.toLowerCase().startsWith("http:");
}

/** De origin van een adres, of "" (geen geldig adres, of "inline" in een CSP-melding). */
export function originOf(url: string): string {
  try {
    const origin = new URL(url).origin;
    return origin === "null" ? "" : origin;
  } catch {
    return "";
  }
}

/** De naam van het inlogvenster van Home Assistant (de helper aan de kant van Home Assistant,
 * infra/home-assistant/platform-popup.js, herkent het eraan). */
export const LOGIN_WINDOW = "platform-ha-login";
/** Wat de helper aan media zegt als de login klaar is (window.opener.postMessage). */
export const LOGIN_DONE = "platform-ha-ingelogd";

/** Een venster van width x height, in het midden van het venster van media. */
export function popupFeatures(
  width: number,
  height: number,
  win: Pick<Window, "screenX" | "screenY" | "outerWidth" | "outerHeight"> = window,
): string {
  const left = Math.max(0, Math.round(win.screenX + (win.outerWidth - width) / 2));
  const top = Math.max(0, Math.round(win.screenY + (win.outerHeight - height) / 2));
  return `popup=yes,width=${width},height=${height},left=${left},top=${top}`;
}

/** Is dit bericht de helper van Home Assistant die zegt dat de login klaar is? */
export function isLoginDone(e: Pick<MessageEvent, "origin" | "data">, origin: string): boolean {
  const data = e.data as { type?: unknown } | null;
  return origin !== "" && e.origin === origin && typeof data === "object" && data?.type === LOGIN_DONE;
}
