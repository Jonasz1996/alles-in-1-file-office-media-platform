// Mijn bestanden per bibliotheek (Jonas 8-12: "iedere bibliotheek apart zoals onderaan mijn
// bestanden maar met grote hoeveelheid files enzo bij, die ik bibliotheek per bibliotheek kan open
// en dichtvouwen en herrangschikken. lijsten moeten blijven zoals ze vroeger waren allemaal onder
// elkaar"). Dit stuk zit in het chunk van Bestanden en is klein: welke bibliotheken je hebt en
// hun hoofdmap (GET /api/v1/blobinfo/sections, zonder te tellen), zodat de sectie Bestanden hun
// hoofdmappen meteen weglaat. De kopregels, in- en uitklappen en herschikken staan in
// LibrarySections.tsx (eigen chunk, alleen met de plugin blobinfo en minstens één bibliotheek).

import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { loadAreas } from "../i18n";
import type { Layout } from "./layout";

export interface Section {
  id: string;
  name: string;
  kind: string;
  root_id: string;
}

export interface Sections {
  root_id: string | null;
  sections: Section[];
  layout: Layout;
}

/** Zo lang wacht de lijst hooguit op de secties; daarna eerst zonder (ze komen er later bij). */
export const SECTIONS_WAIT_MS = 1500;

/** Het attribuut op de lijst van een bibliotheek (de sneltoetsen van Bestanden blijven eruit). */
export const SECTION_LIST = "data-section-list";

type Mod = typeof import("./LibrarySections");

let mod: Mod | null = null;
let loading: Promise<Mod> | null = null;
/** Het laatste antwoord, per gebruiker: terug naar Mijn bestanden staat meteen goed. */
let cache: { user: string; data: Sections } | null = null;

function loadModule(): Promise<Mod> {
  loading ??= Promise.all([import("./LibrarySections"), loadAreas(["blobinfo"])]).then(
    ([m]) => (mod = m),
    (e: unknown) => {
      loading = null; // een volgende keer opnieuw proberen
      throw e;
    },
  );
  return loading;
}

export interface SectionsState {
  /** Je bibliotheken (null: (nog) niet bekend, of geen plugin) */
  data: Sections | null;
  /** Het chunk met de secties, zodra het er is */
  mod: Mod | null;
  /** Mag de lijst nu getoond worden (de secties zijn er, of er komen er geen, of het duurde te
   * lang) */
  settled: boolean;
  /** Een nieuwe volgorde of dichtgeklapte secties (de server bewaart ze apart) */
  setLayout(layout: Layout): void;
}

/**
 * De secties van Mijn bestanden. atRoot: de eigen hoofdmap (geen gast); plugin: staat blobinfo
 * aan (null: nog niet bekend).
 */
export function useSections(user: string | null, atRoot: boolean, plugin: boolean | null): SectionsState {
  const [data, setData] = useState<Sections | null>(() => (user && cache?.user === user ? cache.data : null));
  const [loaded, setLoaded] = useState<Mod | null>(mod);
  const [waited, setWaited] = useState(false);
  const [failed, setFailed] = useState(false);
  const wanted = atRoot && plugin === true && user !== null;

  useEffect(() => {
    if (!atRoot) return;
    const timer = setTimeout(() => setWaited(true), SECTIONS_WAIT_MS);
    return () => clearTimeout(timer);
  }, [atRoot]);

  useEffect(() => {
    if (!wanted || !user) return;
    const controller = new AbortController();
    // Waren er de vorige keer bibliotheken, dan het chunk al meteen mee laden
    if (cache?.user === user && cache.data.sections.length > 0) void loadModule().catch(() => undefined);
    api
      .request<Sections>("GET", "/api/v1/blobinfo/sections", undefined, { signal: controller.signal })
      .then(async (d) => {
        // Zonder bibliotheken: geen secties, en het chunk is niet nodig
        const m = d.sections.length > 0 ? await loadModule() : null;
        if (controller.signal.aborted) return;
        cache = { user, data: d };
        setData(d);
        if (m) setLoaded(m);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true); // gewoon de lijst zoals vroeger
      });
    return () => controller.abort();
  }, [wanted, user]);

  const setLayout = useCallback(
    (layout: Layout) => {
      setData((d) => {
        if (!d) return d;
        const next = { ...d, layout };
        if (user) cache = { user, data: next };
        return next;
      });
    },
    [user],
  );

  const settled =
    !atRoot ||
    plugin === false ||
    failed ||
    waited ||
    (wanted && data !== null && (data.sections.length === 0 || loaded !== null));
  return { data: wanted ? data : null, mod: wanted ? loaded : null, settled, setLayout };
}

/** Na uitloggen of in tests: vergeten. */
export function forgetSections(): void {
  cache = null;
}
