// Foutcodes van Camera's (plugin camera; app/camera.py, app/routers/camera.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  camera_not_configured: { en: "The camera recorder has not been set up (Admin → Plugins)" },
  camera_offline: { en: "The camera recorder cannot be reached" },
  camera_key: { en: "Key expired; reload the page" },
  camera_not_found: { en: "Unknown camera" },
  camera_media: { en: "Not found" },
} satisfies Record<string, { en: string }>;
