// Ingebedde pagina's (plugins home-assistant en homepage): Home Assistant en je eigen homepage
const nl = {
  ha: {
    title: "Home Assistant",
    hint: "Leeg of \"weigert verbinding\"? Zet in Home Assistant bij Instellingen → Systeem → Netwerk \"Send X-Frame-Options\" uit (vóór versie 2026.8: use_x_frame_options: false onder http: in configuration.yaml, dan herstarten). Inloggen gebeurt in Home Assistant zelf; lukt dat hier niet, open het dan in een eigen venster.",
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
