// Foutcodes van Thuis (plugins thuis-*; app/routers/thuis*.py) en Netwerk testen (netwerk-*). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  thuis_invalid: { en: "This value is not valid" },
  thuis_import: { en: "Importing failed" },
  thuis_ha: { en: "Home Assistant could not be reached" },
  no_root: { en: "You have no files of your own" },
  sitecheck_invalid: { en: "This address cannot be checked" },
} satisfies Record<string, { en: string }>;
