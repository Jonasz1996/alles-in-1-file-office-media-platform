// Jarvis (plugin jarvis): the voice assistant, its tab and the button in the bar.
import type { Translation } from "../types";
import type nl from "./jarvis.nl";

const en: Translation<typeof nl> = {
  title: "Jarvis",
  intro: "Say \"{name}\" and ask your question. Jarvis understands Dutch and English and reads its answer aloud.",
  state: {
    uit: "Not listening",
    start: "Starting the microphone…",
    slaapt: "Say \"{name}\"",
    luistert: "Listening…",
    verstaat: "Understanding…",
    denkt: "Thinking…",
    spreekt: "Speaking",
    bevestigt: "Yes or no?",
    fout: "Not working",
  },
  handsfree: "Listen for \"{name}\"",
  handsfreeHelp: "Hands free: Jarvis listens for its name in this tab. Nothing is stored.",
  speak: "Read answers aloud",
  talk: "Talk",
  talkHelp: "Ask a question right away, without the name",
  stopTalk: "Stop",
  stopSpeaking: "Quiet",
  heard: "You said",
  answer: "Jarvis",
  type: "Or type your question…",
  send: "Send",
  newChat: "New conversation",
  openPanel: "Conversation in the panel",
  noAssistant: "Turn on the AI assistant first (Admin → Plugins).",
  needsClick: "Click anywhere on the page so Jarvis may make sound and listen.",
  micDenied: "The browser does not allow the microphone. Allow it via the padlock next to the address.",
  micMissing: "No microphone found.",
  busy: "The assistant is still busy with something else.",
  service: "Speech service",
  serviceOk: "ready ({model})",
  serviceVoice: "reading aloud with the speech service",
  serviceBrowser: "reading aloud with this device's voice",
  tips: {
    title: "Try",
    weather: "Jarvis, what will the weather be like tomorrow?",
    tasks: "Jarvis, put milk on my shopping list",
    files: "Jarvis, which files did I make today?",
    english: "Jarvis, wat staat er vandaag in mijn agenda?",
    stop: "Say \"stop\" or \"thanks\" to let Jarvis sleep.",
  },
  button: "Jarvis",
  buttonOn: "Jarvis is listening (click to stop)",
  buttonOff: "Let Jarvis listen",
};

export default en;
