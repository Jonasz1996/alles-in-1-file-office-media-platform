import type { Translation } from "../types";
import type nl from "./gaming.nl";

const en: Translation<typeof nl> = {
  title: "Gaming",
  intro: "Play the games on your own PC (Sunshine) in the browser, with Moonlight Web.",
  check: "Check again",
  play: "Play",
  state: {
    ok: "Moonlight Web is ready.",
    down: "Moonlight Web does not answer. Is the container running?",
    unset: "Moonlight Web is not set up yet.",
  },
  setUp: "Set up in Admin → Plugins → Gaming (Moonlight)",
  askAdmin: "Ask the admin to set up Moonlight Web.",
  howTitle: "How it works",
  how1: "Your gaming PC runs Sunshine; Moonlight Web is a separate container on the network.",
  how2: "Play opens Moonlight Web in its own window. Log in and pick your PC.",
  how3: "The first time: click the PC icon and enter the code on Sunshine's PIN page.",
  how4: "Pick a game. A controller works right away; F11 or the fullscreen button for the whole screen.",
  outside: "Streaming uses WebRTC over UDP 40000-40100. Away from home you need a TURN server or open ports for that.",
};

export default en;
