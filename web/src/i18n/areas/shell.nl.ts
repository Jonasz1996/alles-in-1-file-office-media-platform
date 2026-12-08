// De schil: balk bovenaan, accountmenu, sneltoetsen, en de pagina's van P0. Altijd geladen.
export default {
  brand: "Platform",
  skip: "Naar inhoud",
  pageTitle: "{title} · Platform",
  explain: "Hoe werkt dit?",
  navigated: "{title}",
  nav: {
    go: "Naar {name}",
    label: "Hoofdmenu",
    toggle: "Menu",
    agenda: "Agenda",
    // Taken (plugin taken, vervangt Microsoft To Do), niet voor een gast
    tasks: "Taken",
    today: "Vandaag",
    dashboard: "Dashboard",
    files: "Bestanden",
    photos: "Foto's",
    shared: "Gedeeld met mij",
    trash: "Prullenbak",
    admin: "Beheer",
    // Fase 5 (M0): alleen als media aan staat
    media: "Media",
    music: "Muziek",
    games: "Games",
    books: "Boeken",
    gaming: "Gaming",
    remote: "Op afstand",
    vaultx: "VaultX",
    transfer: "Bestandsoverdracht",
    qr: "QR-codes",
    sign: "Ondertekenen",
    opnsense: "OPNsense",
    findDevice: "Toestel zoeken",
    browser: "Browser",
    // Gesprekken (plugin gesprekken): chatten en bellen
    chat: "Gesprekken",
    camera: "Camera's",
    // Websites volgen (plugin websites), niet voor een gast
    websites: "Websites",
    // Webscraper (plugin webscraper), niet voor een gast
    webscraper: "Webscraper",
    // Fase 6 (0.8.2): /dubbel, niet voor een gast
    dupes: "Dubbel",
    // Sport (de Strava-vervanger), niet voor een gast
    sport: "Sport",
    sportActivities: "Activiteiten",
    sportWorkouts: "Workouts",
    insights: "Inzichten",
    // Tools (IT-Tools-achtig), ook voor een gast
    tools: "Tools",
    studio: "Studio",
    // Mail en pushmeldingen (plugins mail en ntfy-client), niet voor een gast
    messages: "Mail & meldingen",
    // De downloadpagina van de apps (telefoon, computer, tv), na Beheer
    apps: "Apps",
    // Budget (plugin budget), niet voor een gast; in de groep Thuis
    budget: "Budget",
    // Thuis en Netwerk testen (plugins thuis-* en netwerk-*), niet voor een gast
    thuis: {
      home: "Overzicht",
      vehicles: "Voertuigen",
      plants: "Planten",
      inventory: "Inventaris",
      chores: "Huisonderhoud",
      costs: "Vaste kosten",
      recipes: "Recepten",
      shopping: "Boodschappen",
      documents: "Documentenkluis",
      energy: "Verbruik",
      speedtest: "Snelheidstest",
      sitecheck: "Site-check",
    },
    // Bovenmenu per categorie: de knoppen die een groep openen
    groups: { start: "Start", files: "Bestanden", media: "Media", more: "Meer", thuis: "Thuis", netwerk: "Netwerk" },
  },
  // Fase 6 (Z0): het zoekveld in de balk bovenaan, met Ctrl/Cmd+K (Keuze 45). De suggesties en de
  // pagina /zoeken zijn van Z4
  search: {
    region: "Zoeken in alles",
    label: "Zoeken",
    placeholder: "Zoeken ({keys})",
    placeholderFolder: "Zoeken in deze map ({keys})",
    key: "Naar het zoekveld",
  },
  account: {
    menu: "Accountmenu van {name}",
    account: "Account",
    agenda: "Agenda en contacten",
    theme: "Thema",
    language: "Taal",
    shortcuts: "Sneltoetsen",
    tour: "Rondleiding",
    logout: "Uitloggen",
  },
  theme: {
    label: "Thema",
    light: "Licht",
    dark: "Donker",
    system: "Systeem",
  },
  language: {
    label: "Taal",
    nl: "Nederlands",
    en: "English",
    apply: "Taal wijzigen",
  },
  shortcuts: {
    title: "Sneltoetsen",
    open: "Sneltoetsen tonen",
    empty: "Hier zijn geen sneltoetsen.",
    scopes: {
      agenda: "Agenda",
      taken: "Taken",
      global: "Overal",
      dialog: "In een venster",
      menu: "In een menu",
      browser: "Bestanden",
      viewer: "Bekijken",
      photos: "Foto's",
      trash: "Prullenbak",
      page: "Deze pagina",
      login: "Inloggen",
      albums: "Albums",
      album: "Album",
      photo: "Foto",
      share: "Delen",
      versions: "Versies",
      uploadConflict: "Dubbele bestanden",
      admin: "Beheer",
    },
  },
  notFound: {
    title: "Pagina niet gevonden",
    text: "Deze pagina bestaat niet (meer).",
    home: "Naar het begin",
  },
  noAccess: {
    title: "Geen toegang",
    text: "Je hebt geen toegang tot deze pagina.",
  },
  offline: {
    title: "Geen verbinding",
    text: "De server is niet te bereiken. Zodra je weer online bent, proberen we het vanzelf opnieuw.",
  },
  recoveryCodes: "Herstelcodes",
  recoveryCodesKeep: "Bewaar deze codes op een veilige plek. Elke code werkt één keer.",
  recoveryCodesDone: "Ik heb ze bewaard",
  chunkError: {
    title: "Deze pagina kon niet laden",
    reload: "Pagina herladen",
  },
} as const;
