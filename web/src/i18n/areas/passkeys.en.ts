import type { Translation } from "../types";
import type nl from "./passkeys.nl";

const en: Translation<typeof nl> = {
  login: "Sign in with a passkey",
  or: "or",
  title: "Passkeys",
  help: "Sign in without a password, using your fingerprint, face or your device PIN. A passkey counts as password and second factor together. Only works over https.",
  none: "No passkeys yet.",
  name: "Name (e.g. Phone or Laptop)",
  add: "Add passkey",
  added: "Passkey “{name}” added",
  remove: "Remove",
  removeLabel: "Remove passkey {name}",
  removeTitle: "Remove passkey “{name}”?",
  removeText: "You can no longer sign in with this passkey. Remove it from your device too.",
  removed: "Passkey “{name}” removed",
  created: "Added",
  lastUsed: "Last used",
  never: "Not yet",
  unsupported: "This browser or address does not support passkeys (they only work over https).",
};

export default en;
