// Foutcodes van Weer (plugin weer; app/routers/weer.py). De Nederlandse tekst komt van de
// server, dit is de Engelse.
export default {
  weer_locatie: { en: "Invalid location" },
  weer_bron: { en: "The weather service cannot be reached right now" },
  weer_te_veel: { en: "Too many favourites" },
  weer_radar_uit: { en: "The radar is off (Admin → Plugins → Weather)" },
  weer_frame: { en: "This radar image is no longer available" },
} satisfies Record<string, { en: string }>;
