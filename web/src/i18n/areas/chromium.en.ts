import type { Translation } from "../types";
import type nl from "./chromium.nl";

const en: Translation<typeof nl> = {
  title: "Browser",
  intro: "One Chromium that keeps running: open it from anywhere and carry on where you were, with the same tabs and logins.",
  check: "Check again",
  open: "Open browser",
  here: "Open in this tab",
  state: {
    ok: "The browser is ready.",
    down: "The browser (the container) does not answer. Is it running?",
    auth: "The container refuses the password from Admin → Plugins → Browser.",
    unset: "The browser is not set up yet.",
  },
  setUp: "Set up in Admin → Plugins → Browser (Chromium)",
  blocked: "Your browser blocked the new window. Allow pop-ups for this address, or open the browser in this tab.",
  howTitle: "How it works",
  how1: "Open gives a window of its own that fills the screen, without tabs or toolbar (like the Proxmox console), on the browser's address. You are signed in right away (12 hours, then again through this page).",
  how2: "True full screen, without the title bar too: the button in the browser's sidebar, or F11. Esc or the same button takes you back.",
  how3: "Close the window and the browser keeps running. Open it later on another device and you are where you were.",
  how4: "Downloads land in the browser's Downloads folder. Fetch them through Files in the sidebar, or put them on your NAS with Thunar (menu bottom left): Ctrl+L and smb://address/share.",
  how5: "Your own extension: unpack it into the Extensies folder (in Thunar: right-click the zip) and open Chromium again from the menu bottom left. It then loads at every start, with its settings.",
  only: "Administrators only: the browser has one session, with the logins of whoever uses it. Signing out of the platform closes it right away.",
};

export default en;
