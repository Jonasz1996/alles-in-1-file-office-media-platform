// Foutcodes van Sport (de Strava-vervanger; app/routers/sport.py). De Nederlandse tekst komt van de
// server, dit is de Engelse.
export default {
  sport_too_large: { en: "This file is too large" },
  sport_bad_tiles: { en: "The address must start with https and contain {z}, {x} and {y}" },
  sport_tiles_off: { en: "No map source has been set" },
  sport_tiles_failed: { en: "The map source returned no tile" },
  sport_has_track: { en: "The numbers of an activity with a route come from the route" },
  sport_no_file: { en: "This activity has no file" },
  sport_ft_running: { en: "Taking over from FitTrackee is already running" },
  sport_ft_url: { en: "Invalid FitTrackee address" },
} satisfies Record<string, { en: string }>;
