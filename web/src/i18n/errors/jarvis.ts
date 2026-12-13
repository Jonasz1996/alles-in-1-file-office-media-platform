// Foutcodes van Jarvis (plugin jarvis; app/jarvis.py, app/routers/jarvis.py). De Nederlandse tekst
// komt van de server, dit is de Engelse.
export default {
  jarvis_not_configured: { en: "The speech service has not been set up yet (Admin → Plugins → Jarvis)." },
  jarvis_offline: { en: "The speech service cannot be reached." },
  jarvis_token: { en: "The speech service token is not right." },
  jarvis_starting: { en: "The speech service is still starting (the model is loading)." },
  jarvis_busy: { en: "The speech service is busy; try again in a moment." },
  jarvis_stt: { en: "Converting speech did not work." },
  jarvis_tts: { en: "Reading aloud did not work." },
  jarvis_no_tts: { en: "The speech service has no voice for this; the browser reads aloud." },
  jarvis_audio: { en: "The audio could not be read." },
  jarvis_too_long: { en: "That was too long; ask a shorter question." },
  jarvis_text: { en: "No text." },
} satisfies Record<string, { en: string }>;
