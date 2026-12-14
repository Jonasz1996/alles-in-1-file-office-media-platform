// Browser (plugin chromium)
const nl = {
  title: "Browser",
  intro: "Eén Chromium die blijft draaien: open hem van overal en ga verder waar je was, met dezelfde tabbladen en logins.",
  check: "Opnieuw kijken",
  open: "Browser openen",
  here: "In dit tabblad openen",
  state: {
    ok: "De browser staat klaar.",
    down: "De browser (de container) antwoordt niet. Staat hij aan?",
    auth: "De container weigert het wachtwoord uit Beheer → Plugins → Browser.",
    unset: "De browser is nog niet ingesteld.",
  },
  setUp: "Instellen bij Beheer → Plugins → Browser (Chromium)",
  blocked: "Je browser hield het nieuwe venster tegen. Sta pop-ups toe voor dit adres, of open de browser in dit tabblad.",
  howTitle: "Zo werkt het",
  how1: "Openen geeft een eigen venster over het hele scherm, zonder tabbladen of werkbalk (zoals de Proxmox-console), op het adres van de browser. Je bent er meteen aangemeld (12 uur, daarna opnieuw via deze pagina).",
  how2: "Echt volledig scherm, ook zonder titelbalk: de knop in de zijbalk van de browser, of F11. Met Esc of dezelfde knop ga je terug.",
  how3: "Sluit je het venster, dan blijft de browser draaien. Open hem later op een ander toestel en je bent waar je was.",
  how4: "Downloads komen in de map Downloads van de browser. Haal ze op via Bestanden in de zijbalk, of zet ze op je NAS met Thunar (menu linksonder): Ctrl+L en smb://adres/share.",
  how5: "Een eigen extensie: pak ze uit in de map Extensies (in Thunar: rechtsklik op de zip) en open Chromium opnieuw via het menu linksonder. Ze laadt dan bij elke start, met haar instellingen.",
  only: "Alleen voor beheerders: de browser heeft één sessie, met de logins van wie hem gebruikt. Uitloggen uit het platform sluit hem meteen.",
};

export default nl;
