// Ingebedde pagina's (plugins home-assistant en homepage): Home Assistant en je eigen homepage
const nl = {
  ha: {
    title: "Home Assistant",
    hint: "Zie je het inlogscherm van Home Assistant? Klik op Inloggen: de login (ook met SSO) opent in een apart venster, want de SSO-knop werkt niet binnen dit kader. Daarna sluit het venster en verschijnt Home Assistant hier. Leeg of \"weigert verbinding\"? Zet in Home Assistant bij Instellingen → Systeem → Netwerk \"Send X-Frame-Options\" uit (vóór versie 2026.8: use_x_frame_options: false onder http: in configuration.yaml).",
    login: "Inloggen",
    waiting: "Log in in het venster dat net openging en laat Home Assistant je login onthouden. Daarna sluit het venster vanzelf of sluit je het zelf, en verschijnt Home Assistant hier.",
    popupBlocked: "Je browser hield het inlogvenster tegen. Sta pop-ups toe voor deze site, of gebruik \"In eigen venster openen\".",
  },
  homepage: {
    title: "Homepage",
    hint: "Leeg of \"weigert verbinding\"? De site moet inbedden toestaan (geen X-Frame-Options of frame-ancestors die het verbiedt). Anders: open ze in een eigen venster.",
  },
  open: "In eigen venster openen",
  reload: "Herladen",
  unset: "Nog geen adres ingevuld.",
  setUp: "Instellen bij Beheer → Plugins",
  askAdmin: "Vraag de beheerder het adres in te vullen.",
  blocked: "De browser laat dit adres hier nog niet toe. Herlaad de pagina; helpt dat niet, controleer dan het adres bij Beheer → Plugins.",
  mixed: "Dit is een http-adres: een https-pagina toont het niet ingebed. Gebruik het https-adres, of open het in een eigen venster.",
  frame: "{name} (ingebed)",
};

export default nl;
