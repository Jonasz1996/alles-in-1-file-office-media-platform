// Delen via NAS (plugin nas-shares): de dialoog (nasshare/NasShareDialog.tsx).
export default {
  title: "{name} delen via NAS",
  intro: "Maak van deze map een eigen share. Via SMB en NFS koppel je dan alleen deze map, niet al je bestanden.",
  name: "Naam van de share",
  nameHint: "Letters, cijfers, - _ of . (max 63).",
  create: "Share maken",
  isShare: "Share {name} (map {folder}). Koppelen met:",
  protocols: {
    smb: "Windows / macOS (SMB)",
    nfs: "Linux / Proxmox (NFS)",
    sftp: "SFTP",
    ftp: "FTP",
  },
  noRight: "jij hebt hier nog geen recht voor",
  askAdmin: "Je hebt nog geen NAS-recht: de beheerder zet dat aan in Beheer → NAS-toegang.",
  noProtocols: "Er staat nog geen NAS-protocol aan (Beheer → Plugins: SMB of NFS).",
  login: "Inloggen met je e-mailadres en een app-wachtwoord (Account → App-wachtwoorden). NFS gaat per IP-adres (Beheer → Plugins → NFS → Clients).",
  copy: "Kopiëren",
  copied: "Gekopieerd",
  copyFailed: "Kopiëren lukte niet",
  remove: "Share weghalen",
  removed: "Share {name} weggehaald (de map blijft)",
};
