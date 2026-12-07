// Foutcodes van Budget (plugin budget; app/routers/budget.py). De Nederlandse tekst komt van de
// server, dit is de Engelse.
export default {
  budget_invalid: { en: "This value is not valid" },
  budget_import: { en: "Importing failed" },
  budget_owner: { en: "Only the owner of this budget can do this" },
} satisfies Record<string, { en: string }>;
