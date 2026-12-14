// Foutcodes van Bestandsoverdracht (plugin overdracht; app/routers/overdracht.py). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  bad_header: { en: "{header} must be a number from 1 to {max}" },
  transfer_not_found: { en: "This transfer does not exist (anymore)" },
  transfer_expired: { en: "This transfer has expired" },
  transfer_used_up: { en: "This transfer has been downloaded as often as allowed" },
  transfer_full: { en: "This upload link is full" },
  wrong_kind: { en: "That is not possible with this transfer" },
  transfer_not_yet: { en: "This transfer is not available yet" },
  transfer_ip: { en: "This transfer is not available from this network" },
  transfer_e2e: { en: "That is not possible with an end-to-end encrypted transfer" },
  bad_network: { en: "Not a valid IP address or subnet" },
  too_many_links: { en: "Too many links" },
} satisfies Record<string, { en: string }>;
