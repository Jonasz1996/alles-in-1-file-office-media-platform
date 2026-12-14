import type { Translation } from "../types";
import type nl from "./gaming.nl";

const en: Translation<typeof nl> = {
  title: "Gaming",
  intro: "Play the games on your own PC (Sunshine) in the browser, with Moonlight Web.",
  check: "Check again",
  reload: "Reload",
  play: "Play",
  own: "In its own window",
  fullscreen: "Fullscreen",
  fullscreenFailed: "Fullscreen does not work in this browser.",
  frame: "Moonlight Web",
  hint: "Click the picture of a game: the screen fills up and the mouse is captured. Hold Esc to let go.",
  noHelper:
    "Games open in a new tab: Moonlight Web does not have the media add-on yet. Update the container (infra/gaming).",
  blocked: "The browser blocked Moonlight Web. Reload the page (Ctrl+Shift+R) or open it in its own window.",
  mixed:
    "Media runs over https and Moonlight Web over http: the browser does not show that in the page. Put Moonlight Web behind your proxy with https (see infra/gaming) or play in its own window.",
  site: "Moonlight Web is on another domain than media and cannot log in inside the page. Open media and Moonlight Web on the same domain (e.g. media.<domain> and moonlight.<domain>) or play in its own window.",
  state: {
    ok: "Moonlight Web is ready.",
    down: "Moonlight Web does not answer. Is the container running?",
    unset: "Moonlight Web is not set up yet.",
  },
  setUp: "Set up in Admin → Plugins → Gaming (Moonlight)",
  askAdmin: "Ask the admin to set up Moonlight Web.",
  howTitle: "How it works",
  how1: "Your gaming PC runs Sunshine; Moonlight Web is a separate container on the network.",
  how2: "Moonlight Web is in the page above. Log in and pick your PC.",
  how2Own: "Play opens Moonlight Web in its own window. Log in and pick your PC.",
  how3: "The first time: click the PC icon and enter the code on Sunshine's PIN page.",
  how4: "Pick a game and click the picture: fullscreen, mouse captured. A controller works right away (over https).",
  outside: "Streaming uses WebRTC over UDP 40000-40100. Away from home you need a TURN server or open ports for that.",
};

export default en;
