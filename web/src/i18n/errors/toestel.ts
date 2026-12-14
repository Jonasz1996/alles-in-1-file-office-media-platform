// Foutcodes van Toestel zoeken (plugin toestel-zoeken; app/routers/toestel_zoeken.py). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  toestel_token: { en: "This device is not (or no longer) registered with Find my device" },
  toestel_off: { en: "Find my device is switched off on this device" },
  toestel_bad_location: { en: "A location needs both lat and lon" },
  toestel_bad_name: { en: "Give the device a name" },
  toestel_tiles_off: { en: "No map source has been set" },
  toestel_tiles_failed: { en: "The map source returned no tile" },
} satisfies Record<string, { en: string }>;
