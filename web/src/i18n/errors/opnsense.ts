// Foutcodes van OPNsense (plugin opnsense; app/opnsense/*.py, app/routers/opnsense.py). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  opnsense_not_configured: {
    en: "Fill in the address, API key and secret first (Admin → Plugins → OPNsense)",
  },
  opnsense_url: { en: "Give the OPNsense address, e.g. https://192.168.1.1" },
  opnsense_tls: {
    en: "The OPNsense certificate cannot be verified (self-signed?): turn off ‘Verify certificate’, or give OPNsense a valid certificate",
  },
  opnsense_unreachable: { en: "OPNsense cannot be reached" },
  opnsense_auth: { en: "OPNsense refuses the API key or secret" },
  opnsense_forbidden: { en: "Not allowed: give the privilege ‘{right}’" },
  opnsense_not_found: { en: "This OPNsense does not know this (too old a version?)" },
  opnsense_status: { en: "OPNsense returned error {status_code}" },
  opnsense_bad_response: { en: "OPNsense gave an unexpected answer" },
  opnsense_not_in_history: { en: "This version is no longer in the OPNsense history" },
  opnsense_restore_failed: { en: "OPNsense: {detail}" },
  opnsense_reboot_failed: { en: "OPNsense did not reboot" },
  opnsense_login: { en: "OPNsense refuses the username or password" },
  opnsense_too_large: { en: "Too large for a config (at most 50 MB)" },
  opnsense_encrypted: { en: "This file is encrypted: give the password" },
  opnsense_invalid: { en: "This is not an OPNsense config" },
  opnsense_cipher: { en: "We do not know this OPNsense encryption" },
  opnsense_password: { en: "Wrong password for this file" },
  opnsense_unreadable: { en: "This version cannot be read (a different app secret?)" },
} satisfies Record<string, { en: string }>;
