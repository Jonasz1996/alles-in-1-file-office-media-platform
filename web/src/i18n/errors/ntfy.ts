// Foutcodes van Meldingen op je telefoon (plugin ntfy; app/routers/ntfy.py) en Pushmeldingen
// (plugin ntfy-client; app/routers/ntfy_client.py: ntfy_ + de code van ClientError). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  ntfy_off: { en: "Turn on Notifications on your phone first" },
  ntfy_too_many: { en: "Too many" },
  ntfy_exists: { en: "You already follow that topic" },
  ntfy_topic: { en: "A topic: letters, digits, - and _ (at most 64)" },
  ntfy_auth: { en: "The ntfy server refuses the login" },
  ntfy_unreachable: { en: "The ntfy server cannot be reached" },
  ntfy_server: { en: "The ntfy server returned an error" },
  ntfy_builtin: { en: "The platform's built-in notifications can only be read here" },
} satisfies Record<string, { en: string }>;
