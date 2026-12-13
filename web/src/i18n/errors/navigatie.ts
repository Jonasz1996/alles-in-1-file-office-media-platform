// Foutcodes van Navigatie (plugin navigatie; app/routers/navigatie.py, app/navigatie/route.py).
// De Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  navigatie_compressie: { en: "Unknown compression in the map" },
  navigatie_bron: { en: "The map source cannot be read right now" },
  navigatie_geen_route: { en: "No route found" },
  navigatie_geen_routeserver: { en: "No route server has been set up yet (Admin → Plugins → Navigation)" },
  navigatie_routeserver: { en: "The route server returned an error" },
  navigatie_routeserver_plat: { en: "The route server is not responding" },
  navigatie_profiel: { en: "Unknown means of transport" },
  navigatie_punten: { en: "Choose a start and a destination" },
  navigatie_zoeken: { en: "Search failed, please try again later" },
} satisfies Record<string, { en: string }>;
