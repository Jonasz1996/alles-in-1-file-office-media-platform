import type { Translation } from "../types";
import type nl from "./blobinfo.nl";

const en: Translation<typeof nl> = {
  title: "Storage of {name}",
  totals:
    "{n} file(s) or version(s), {logical} in total; on disk {unique} (identical content only once)",
  stored: "with copies {stored}",
  noSplit:
    "Copies per library is off (PLATFORM_BLOB_SPLIT): the storage itself decides the number of copies.",
  none: "No content (empty folder or empty file).",
  blob: "Blob",
  role: "What",
  size: "Size",
  copiesHead: "Copies",
  place: "Folder on disk",
  refs: "References",
  current: "Current content",
  version: "Earlier version",
  versionOf: "Version of {date}",
  files: "{n} file(s) in this folder",
  copies: "{n}×",
  unknown: "unknown",
  onNas: "1× (on the NAS)",
  missing: "not found",
  more: "Only the 200 largest blobs are shown.",
  explain:
    "A blob is the content itself, stored by its SHA-256. Files with identical content share one blob (same color). An arrow (2× → 3×) means the blob moves in the next round.",
};

export default en;
