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
  // Advanced (13-12)
  advanced: "Advanced: expiry, read-only, IP addresses",
  expires: "Works until",
  expiresHint: "Empty = always. After that SMB and NFS no longer offer the share (an existing NFS mount keeps working until it remounts).",
  readOnly: "Read-only (also for users with write access; over NFS only for users who only have read access there)",
  ips: "Only from these IP addresses or networks",
  ipsHint: "For example 192.168.1.0/24, one per line. Empty = any address in the LAN.",
  downloadsHint: "A maximum number of downloads over SFTP, SMB, FTP or NFS? Create a File transfer and turn on \"Also over SFTP, SMB, FTP and NFS\" there.",
  save: "Save",
  saved: "Saved",
  expired: "This share has expired: SMB and NFS no longer offer it.",
};

export default en;
