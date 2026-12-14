// RustDesk (plugin rustdesk)
const nl = {
  title: "Op afstand",
  intro: "Computers op afstand bedienen met RustDesk, over je eigen server in plaats van die van RustDesk.",
  check: "Opnieuw kijken",
  state: {
    ok: "De RustDesk-server antwoordt.",
    down: "De RustDesk-server antwoordt niet (TCP 21116). Staan hbbs en hbbr aan?",
    unset: "De RustDesk-server is nog niet ingesteld.",
  },
  setUp: "Instellen bij Beheer → Plugins → RustDesk",
  askAdmin: "Vraag de beheerder om de RustDesk-server in te stellen.",
  rows: { idServer: "ID-server", relay: "Relayserver", key: "Sleutel" },
  copy: "Kopiëren",
  copied: "Gekopieerd.",
  web: "RustDesk in de browser",
  download: "RustDesk downloaden",
  howTitle: "Een toestel instellen",
  how1: "Installeer RustDesk op de computer die je wilt bedienen en op die waarmee je bedient.",
  how2: "In RustDesk: Instellingen → Netwerk → ID/relayserver. Neem de ID-server, relayserver en sleutel hierboven over.",
  how3: "Op de computer die je bedient: noteer de ID en het wachtwoord, en geef die in op de andere computer.",
};

export default nl;
