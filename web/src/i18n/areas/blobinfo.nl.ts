// Opslag per bestand (plugin blobinfo): de dialoog (blobinfo/BlobInfoDialog.tsx).
export default {
  title: "Opslag van {name}",
  totals:
    "{n} bestand(en) of versie(s), samen {logical}; op de schijf {unique} (dezelfde inhoud maar één keer)",
  stored: "met kopieën {stored}",
  noSplit:
    "Kopieën per bibliotheek staat uit (PLATFORM_BLOB_SPLIT): het aantal kopieën bepaalt de opslag zelf.",
  none: "Geen inhoud (lege map of leeg bestand).",
  blob: "Blob",
  role: "Wat",
  size: "Grootte",
  copiesHead: "Kopieën",
  place: "Map op de schijf",
  refs: "Verwijzingen",
  current: "Inhoud van nu",
  version: "Eerdere versie",
  versionOf: "Versie van {date}",
  files: "{n} bestand(en) in deze map",
  copies: "{n}×",
  unknown: "onbekend",
  onNas: "1× (op de NAS)",
  missing: "niet gevonden",
  more: "Alleen de 200 grootste blobs staan hier.",
  explain:
    "Een blob is de inhoud zelf, opgeslagen op haar SHA-256. Bestanden met dezelfde inhoud delen één blob (zelfde kleur). Een pijl (2× → 3×) betekent dat de blob bij de volgende ronde verhuist.",
};
