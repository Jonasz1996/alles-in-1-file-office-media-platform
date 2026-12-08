// Embedded pages (plugins home-assistant and homepage)
import type { Translation } from "../types";
import type nl from "./inbedden.nl";

const en: Translation<typeof nl> = {
  ha: {
    title: "Home Assistant",
    hint: "Empty or \"refused to connect\"? In Home Assistant, turn off \"Send X-Frame-Options\" under Settings → System → Network (before version 2026.8: use_x_frame_options: false under http: in configuration.yaml, then restart). You log in on Home Assistant itself; if that does not work here, open it in its own window.",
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
