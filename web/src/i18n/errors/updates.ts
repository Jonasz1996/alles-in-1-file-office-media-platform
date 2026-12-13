// Foutcodes van Over & updates (plugin updates; app/routers/updates.py). De Nederlandse tekst komt
// van de server, dit is de Engelse.
export default {
  updates_source: { en: "GitHub returned no releases" },
  updates_managed: { en: "Managed by ClusterForge: update via ClusterForge" },
  updates_no_updater: { en: "This installation has no self-update (run install.sh again)" },
  updates_bad_tag: { en: "Not a valid version" },
  updates_running: { en: "An update is already running" },
  updates_unknown_tag: { en: "That version is not among the releases" },
  updates_write: { en: "Could not write the update request" },
} satisfies Record<string, { en: string }>;
