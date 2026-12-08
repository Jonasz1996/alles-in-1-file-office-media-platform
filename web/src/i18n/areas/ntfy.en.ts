import type { Translation } from "../types";
import type nl from "./ntfy.nl";

const en: Translation<typeof nl> = {
  title: "Notifications on your phone",
  intro: "Get the notifications of the bell as push notifications too, with the free ntfy app (Android, iOS) or in a browser.",
  turnOn: "Turn on",
  turnOff: "Turn off",
  renew: "New secret address",
  renewConfirm: "The old address stops working. You need to add it again in the ntfy app.",
  server: "Server",
  topic: "Topic (secret)",
  steps: "In the ntfy app: Settings → Connection protocol: JSON stream. Then + → Use another server, and fill in the server and topic below.",
  stepsOwn: "In the ntfy app: + → Use another server, fill in the server and topic below and log in with your user of that ntfy server.",
  secret: "Anyone who knows this topic can read your notifications. Don't share it; if in doubt, make a new address.",
  copy: "Copy",
  copied: "Copied",
  test: "Send test notification",
  testSent: "Test notification sent: check your phone",
  qrAlt: "QR code to follow this topic in the ntfy app",
  qrHelp: "Scan with your phone: the ntfy app opens and follows this topic right away.",
  qrOpen: "Open on this phone",
};

export default en;
