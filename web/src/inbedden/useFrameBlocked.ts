// Een ingebed adres dat de CSP van dit tabblad nog niet kent (plugins home-assistant, homepage
// en gaming; docs/inbedden.md). De CSP hoort bij het geladen document: wie de plugin net aanzette
// of het adres wijzigde, heeft in dit tabblad nog de oude, zonder dit adres in frame-src.
// Blokkeert de browser het frame daarom, dan één keer herladen: de server geeft dan de nieuwe CSP
// (main.web_csp). Lukt dat niet (net al herladen), dan geeft de hook true: de pagina zegt het.
import { useEffect, useState } from "react";
import { originOf } from "./embed";

const EMBED_RELOAD = "platform-embed-reload";

/** Eén keer herladen per 30 s (zoals App.reloadOnce): daarna blijft de melding staan. */
function reloadOnce(): boolean {
  try {
    const last = Number(sessionStorage.getItem(EMBED_RELOAD) ?? 0);
    if (Date.now() - last < 30_000) return false;
    sessionStorage.setItem(EMBED_RELOAD, String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

/** true als de CSP het frame met dit adres blokkeert en herladen niet meer hielp. */
export function useFrameBlocked(url: string | null | undefined): boolean {
  const [blocked, setBlocked] = useState(false);
  useEffect(() => {
    const origin = url ? originOf(url) : "";
    if (!origin) return;
    const onViolation = (e: SecurityPolicyViolationEvent) => {
      const directive = e.effectiveDirective || e.violatedDirective;
      if (!directive.startsWith("frame-src") && !directive.startsWith("child-src")) return;
      if (originOf(e.blockedURI) !== origin) return;
      if (!reloadOnce()) setBlocked(true);
    };
    document.addEventListener("securitypolicyviolation", onViolation);
    return () => document.removeEventListener("securitypolicyviolation", onViolation);
  }, [url]);
  return blocked;
}
