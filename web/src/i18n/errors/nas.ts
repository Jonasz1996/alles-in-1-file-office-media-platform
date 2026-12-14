// Foutcodes van de NAS-shares (plugin nas-shares; app/routers/nas_shares.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  nas_share_not_found: { en: "Share not found" },
  nas_share_guest: { en: "A guest cannot create a share" },
  nas_share_folder: { en: "Choose a folder (not your home folder)" },
  nas_share_exists: { en: "There already is a share with that name, or for this folder" },
} satisfies Record<string, { en: string }>;
