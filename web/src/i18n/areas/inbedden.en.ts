// Embedded pages (plugins home-assistant and homepage)
import type { Translation } from "../types";
import type nl from "./inbedden.nl";

const en: Translation<typeof nl> = {
  ha: {
    title: "Home Assistant",
    hint: "Seeing the Home Assistant login screen? Click Log in: the login (SSO too) opens in a separate window, because the SSO button does not work inside this frame. Afterwards the window closes and Home Assistant appears here. Empty or \"refused to connect\"? In Home Assistant, turn off \"Send X-Frame-Options\" under Settings → System → Network (before version 2026.8: use_x_frame_options: false under http: in configuration.yaml).",
    login: "Log in",
    waiting: "Log in in the window that just opened and let Home Assistant remember your login. Then the window closes by itself or you close it, and Home Assistant appears here.",
    popupBlocked: "Your browser blocked the login window. Allow pop-ups for this site, or use \"Open in its own window\".",
  },
  homepage: {
    title: "Homepage",
    hint: "Empty or \"refused to connect\"? The site has to allow embedding (no X-Frame-Options or frame-ancestors forbidding it). Otherwise: open it in its own window.",
  },
  open: "Open in its own window",
  reload: "Reload",
  unset: "No address yet.",
  setUp: "Set up in Admin → Plugins",
  askAdmin: "Ask the admin to fill in the address.",
  blocked: "The browser does not allow this address here yet. Reload the page; if that does not help, check the address in Admin → Plugins.",
  mixed: "This is an http address: an https page does not show it embedded. Use the https address, or open it in its own window.",
  frame: "{name} (embedded)",
};

export default en;
