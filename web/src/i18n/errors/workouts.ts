// Foutcodes van Workouts (plugin workouts; app/routers/workouts.py). De Nederlandse tekst komt
// van de server, dit is de Engelse.
export default {
  workouts_not_found: { en: "Not found" },
  workouts_exercise: { en: "Unknown exercise" },
  workouts_too_many: { en: "Too many" },
  workouts_standard: { en: "A standard exercise cannot be changed or deleted" },
  workouts_in_use: { en: "This exercise is in a routine or session" },
  workouts_wger: { en: "Import from wger failed" },
  workouts_muscle: { en: "Unknown muscle" },
  workouts_month: { en: "Invalid month" },
  workouts_photo: { en: "That photo cannot be added" },
} satisfies Record<string, { en: string }>;
