// Foutcodes van Voeding (plugin voeding; app/routers/voeding.py). De Nederlandse tekst komt van
// de server, dit is de Engelse.
export default {
  voeding_not_found: { en: "Not found" },
  voeding_in_use: { en: "This food is in your diary or a plan" },
  voeding_off: { en: "Open Food Facts is not reachable" },
  voeding_too_many: { en: "Too many" },
  voeding_wger: { en: "Import from wger failed" },
} satisfies Record<string, { en: string }>;
