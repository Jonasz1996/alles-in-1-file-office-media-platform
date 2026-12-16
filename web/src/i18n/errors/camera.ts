// Foutcodes van Camera's (plugin camera; app/camera.py, app/routers/camera.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  camera_not_configured: { en: "The camera recorder has not been set up (Admin → Plugins)" },
  camera_offline: { en: "The camera recorder cannot be reached" },
  camera_key: { en: "Key expired; reload the page" },
  camera_not_found: { en: "Unknown camera" },
  camera_media: { en: "Not found" },
  camera_token: { en: "The camera recorder refuses the token" },
  // Opnames beheren (Jonas 8-12, opnemer 1.2.0)
  camera_old: { en: "Update the camera recorder (infra/camera, version 1.2.0 or newer)" },
  camera_period: { en: "Pick a stretch of at most {hours} hours" },
  camera_no_recording: { en: "No recordings in that stretch" },
  camera_pin_not_found: { en: "That stretch is not pinned (any more)" },
  camera_clip_failed: { en: "Making the clip did not work" },
  // {detail}: de reden van de opnemer, door de server vertaald (app/vertaal.py)
  camera_invalid: { en: "The camera recorder did not accept that: {detail}" },
  camera_onvif: { en: "{detail}" },
} satisfies Record<string, { en: string }>;
