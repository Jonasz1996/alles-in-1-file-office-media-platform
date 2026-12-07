import type { Translation } from "../types";
import type nl from "./nasshare.nl";

const en: Translation<typeof nl> = {
  title: "Share {name} over NAS",
  intro: "Make this folder its own share. Over SMB and NFS you then mount only this folder, not all your files.",
  name: "Share name",
  nameHint: "Letters, digits, - _ or . (max 63).",
  create: "Create share",
  isShare: "Share {name} (folder {folder}). Connect with:",
  protocols: {
    smb: "Windows / macOS (SMB)",
    nfs: "Linux / Proxmox (NFS)",
    sftp: "SFTP",
    ftp: "FTP",
  },
  noRight: "you have no access for this yet",
  askAdmin: "You have no NAS access yet: the administrator turns it on in Admin → NAS access.",
  noProtocols: "No NAS protocol is on yet (Admin → Plugins: SMB or NFS).",
  login: "Sign in with your email address and an app password (Account → App passwords). NFS goes by IP address (Admin → Plugins → NFS → Clients).",
  copy: "Copy",
  copied: "Copied",
  copyFailed: "Could not copy",
  remove: "Remove share",
  removed: "Share {name} removed (the folder stays)",
};

export default en;
