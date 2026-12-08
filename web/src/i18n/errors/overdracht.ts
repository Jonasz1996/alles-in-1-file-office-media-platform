// Foutcodes van Bestandsoverdracht (plugin overdracht; app/routers/overdracht.py). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  transfer_not_found: { en: "This transfer does not exist (anymore)" },
  transfer_expired: { en: "This transfer has expired" },
  transfer_used_up: { en: "This transfer has been downloaded as often as allowed" },
  transfer_full: { en: "This upload link is full" },
  wrong_kind: { en: "That is not possible with this transfer" },
} satisfies Record<string, { en: string }>;
