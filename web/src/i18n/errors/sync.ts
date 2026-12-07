// Synchroniseren (plugin sync): de fouten van /api/v1/sync
export default {
  sync_bad_device_id: { en: "This is not a valid device ID" },
  sync_own_device: { en: "This is the device ID of the platform itself" },
  sync_device_exists: { en: "This device is already there" },
  sync_unknown_device: { en: "Add the device first" },
  sync_bad_folder_id: { en: "Invalid folder ID" },
  sync_bad_type: { en: "Invalid folder type" },
  sync_folder_taken: { en: "This folder ID is already in use on the platform" },
  sync_bad_folder: { en: "Choose one of your own folders" },
  sync_folder_used: { en: "This folder is already being synced" },
  sync_no_user: { en: "User not found" },
  sync_not_sendonly: { en: "Only for a send-only folder" },
  sync_not_receiveonly: { en: "Only for a receive-only folder" },
  sync_bad_identity: { en: "Certificate and key do not belong together" },
} satisfies Record<string, { en: string }>;
