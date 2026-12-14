// Externe opslag (plugin extern): de fouten van /api/v1/extern
export default {
  extern_exists: { en: "Already exists" },
  extern_not_dir: { en: "This is not a folder" },
  extern_is_dir: { en: "This is a folder" },
  extern_not_empty: { en: "The folder is not empty" },
  extern_denied: { en: "The server refuses this" },
  extern_auth: { en: "The server refuses the login" },
  extern_unreachable: { en: "The server cannot be reached" },
  extern_closed: {
    en: "The server closes the connection right away, before the login: it does not allow this address (hosts allow)",
  },
  extern_no_share: {
    en: "This share does not exist on the server. Leave Share empty to see all shares",
  },
  extern_no_share_list: {
    en: "The server does not give its list of shares. Enter the name of a share in the connection",
  },
  extern_no_room: { en: "No space left on the server" },
  extern_invalid: { en: "Invalid name or setting" },
  extern_unsupported: { en: "The server does not support this" },
  extern_host_key: {
    en: "The server has a different key than before: check the server, then clear the remembered key in the connection",
  },
  extern_too_many: { en: "Too many connections" },
  extern_server: { en: "Error from the server" },
  extern_readonly: { en: "This connection is read only" },
  extern_files_denied: { en: "Files refuses this" },
  extern_files_no_room: { en: "Files refuses this: no space left" },
  extern_files_exists: { en: "Files refuses this: already exists" },
  extern_files_is_dir: { en: "Files refuses this" },
  extern_files_not_dir: { en: "Files refuses this" },
  extern_files_invalid: { en: "Files refuses this" },
} satisfies Record<string, { en: string }>;
