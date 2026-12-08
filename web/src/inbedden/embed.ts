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
