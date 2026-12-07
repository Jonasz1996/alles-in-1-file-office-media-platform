// Foutcodes van de AI-assistent (plugin assistent; app/routers/assistent.py, app/assistent.py).
// De Nederlandse tekst komt van de server, dit is de Engelse. In de stroom (type "error") komen
// dezelfde codes zonder het voorvoegsel assistent_; de web-app zet het ervoor.
export default {
  assistent_url: { en: "The address of the AI server is not right (Admin → Plugins → AI assistant)." },
  assistent_offline: { en: "The AI server does not answer. Try again in a moment." },
  assistent_not_loaded: {
    en: 'No model is loaded on the AI server right now. Load it with the "Load model" button and try again.',
  },
  assistent_other_model: {
    en: "Another model ({model}) is loaded on the AI server right now. The assistant never loads a different model; try again later.",
  },
  assistent_load: { en: "Loading the model did not work (or took too long). Try again later." },
  assistent_not_found: { en: "The model {model} is not on the AI server." },
  assistent_no_target: {
    en: "No model has been chosen yet. An admin chooses it in Admin → Plugins → AI assistant, or loads it here once.",
  },
  assistent_busy: { en: "The AI server is too busy right now. Try again in a moment." },
  assistent_pause: { en: "The GPU is reserved for something else until {until}. Try again after that." },
  assistent_timeout: { en: "The AI server did not answer in time (the GPU may be busy). Try again later." },
  assistent_server: { en: "The AI server returned an error. Try again." },
  assistent_image: { en: "This image cannot be read." },
  assistent_no_vision: { en: "The loaded model cannot look at images." },
} satisfies Record<string, { en: string }>;
