// Foutcodes van Boodschappen (plugin boodschappen; app/routers/boodschappen.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  shop_not_found: { en: "List not found" },
  shop_item_not_found: { en: "Not found on this list" },
  shop_owner: { en: "Only the owner of the list can do this" },
  shop_category: { en: "Unknown aisle" },
  shop_too_many: { en: "Too many lists" },
  shop_full: { en: "The list is full" },
} satisfies Record<string, { en: string }>;
