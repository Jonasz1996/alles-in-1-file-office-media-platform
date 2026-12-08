import type { Translation } from "../types";
import type nl from "./vaultx.nl";

const en: Translation<typeof nl> = {
  title: "VaultX",
  intro:
    "VaultX now and then puts an encrypted, read-only copy of your vaults and notes here. If VaultX is down, open them in the viewer with your passphrase and master password: everything happens in your browser.",
  open: "Open viewer",
  download: "Download newest",
  none: "No snapshot yet",
  noneText: "In VaultX, turn on sync with media under Integrations, with the token from Admin → Plugins → VaultX.",
  noViewer: "VaultX has not sent a viewer yet.",
  list: "Snapshots",
  created: "Created",
  instance: "Instance",
  version: "Version",
  items: "Items",
  notes: "Notes",
  size: "Size",
  // De laatste poging van VaultX (bugfixronde 8/12 punt 12), ook als ze geweigerd werd
  lastOk: "Last attempt by VaultX: {when}, {what}: succeeded.",
  lastFailed: "Last attempt by VaultX: {when}, {what}: refused ({error}).",
  setUp: "Set up in Admin → Plugins",
};
export default en;
