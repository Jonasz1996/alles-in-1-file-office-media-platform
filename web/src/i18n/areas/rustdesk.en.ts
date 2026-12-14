import type { Translation } from "../types";
import type nl from "./rustdesk.nl";

const en: Translation<typeof nl> = {
  title: "Remote",
  intro: "Control computers remotely with RustDesk, over your own server instead of RustDesk's.",
  check: "Check again",
  state: {
    ok: "The RustDesk server answers.",
    down: "The RustDesk server does not answer (TCP 21116). Are hbbs and hbbr running?",
    unset: "The RustDesk server is not set up yet.",
  },
  setUp: "Set up in Admin → Plugins → RustDesk",
  askAdmin: "Ask the admin to set up the RustDesk server.",
  rows: { idServer: "ID server", relay: "Relay server", key: "Key" },
  copy: "Copy",
  copied: "Copied.",
  web: "RustDesk in the browser",
  download: "Download RustDesk",
  howTitle: "Set up a device",
  how1: "Install RustDesk on the computer you want to control and on the one you control it from.",
  how2: "In RustDesk: Settings → Network → ID/relay server. Copy the ID server, relay server and key above.",
  how3: "On the computer you control: note the ID and password, and enter them on the other computer.",
};

export default en;
