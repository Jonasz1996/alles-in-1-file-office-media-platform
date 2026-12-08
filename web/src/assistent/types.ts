// De AI-assistent (plugin assistent, docs/assistent.md): de vorm van wat de server stuurt en wat
// het paneel bewaart.

/** Eén tool zoals de server hem beschrijft (app/assistent_tools.py, for_web). */
export interface ToolSpec {
  name: string;
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  path: string;
  alt_path: string;
  query: string[];
  body: string[];
  raw_body: string;
  write: boolean;
  kind: "api" | "text" | "image" | "navigate" | "page";
  confirm: string;
  params: string[];
  /** Wat van het antwoord naar het model gaat ("sleutel", "sleutel:N", "sleutel[a,b]") */
  pick?: string[];
  /** Waar de bevestiging de naam van het doel opzoekt ({x} = parameter) */
  lookup?: string;
}

/** GET /api/v1/assistent/status */
export interface Status {
  configured: boolean;
  reachable: boolean;
  model: string | null;
  loaded: boolean;
  vision: boolean;
  tools_ok: boolean;
  context?: number;
  error: { code: string; message: string; [k: string]: unknown } | null;
  queue: { active: number; waiting: number };
  pauses: string[];
  tools: ToolSpec[];
  /** Een laadbeurt die nu loopt (app/assistent_laden.py) */
  loading: Loading | null;
  /** Er is niets geladen: wat de knop "Model laden" zou laden */
  load: LoadOffer | null;
  /** Hoe lang het antwoord van een tool mag zijn (tekens; past bij het venster van het model) */
  result_chars?: number;
}

/** Een laadbeurt: hoe lang bezig en hoe lang ongeveer in totaal (s; een schatting). */
export interface Loading {
  model: string;
  elapsed: number;
  expected: number;
}

export interface LoadOffer {
  /** Het model dat de knop laadt; null: een beheerder kiest uit choices */
  model: string | null;
  /** Geschatte laadtijd (s) */
  expected: number | null;
  /** Het ingestelde model staat niet op de AI-server */
  missing: boolean;
  /** Alleen voor een beheerder, als model null is: de taalmodellen op de server */
  choices: string[];
  /** Pauzevenster: de GPU is tot dan voor iets anders gereserveerd ("HH:MM") */
  until: string | null;
}

export interface ChatImage {
  file_id?: string;
  /** base64-JPEG of een data-URL (een afbeelding van je apparaat of een beeld van de video) */
  data?: string;
  /** Alleen voor het paneel: wat het is */
  label?: string;
  /** Een schermafbeelding van Scherm meesturen: alleen de nieuwste gaat naar het model */
  scherm?: boolean;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export type ToolState = "pending" | "running" | "done" | "error" | "denied";

export interface Msg {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  images?: ChatImage[];
  tool_calls?: ToolCall[];
  tool_name?: string;
  /** Alleen voor het paneel */
  tool_call_id?: string;
  state?: ToolState;
  error?: string;
}

/** Eén regel uit de stroom van POST /api/v1/assistent/chat (app/assistent.chat) of
 * /api/v1/assistent/load (app/assistent_laden.follow). */
export type StreamEvent =
  | ({ type: "loading" } & Loading)
  | { type: "loaded"; model: string; seconds: number }
  | { type: "queue"; position: number }
  | { type: "pause"; until: string }
  | { type: "start"; model: string }
  | { type: "wait" }
  | { type: "thinking" }
  | { type: "delta"; text: string }
  | { type: "tool_calls"; calls: ToolCall[] }
  | { type: "done" }
  | { type: "error"; code: string; message: string; [k: string]: unknown };

/** Wat er op de pagina staat (context.ts); de server zet het in de systeemprompt
 * (app/assistent.py, page_lines). Voor het naar het model gaat, worden de ids kort (refs.ts). */
export interface PageContext {
  pad: string;
  /** De id van de app (nav/apps.ts): welke tools erbij horen (app/assistent_tools.select) */
  app?: string;
  /** De naam van het onderdeel (pages.ts) */
  onderdeel?: string;
  /** Het gekozen tabblad (van buiten naar binnen, met ›) */
  tabblad?: string;
  titel?: string;
  /** Dit adres is geen pagina ("Pagina niet gevonden") */
  bestaat_niet?: boolean;
  /** Pagina meesturen staat uit: alleen het adres */
  uit?: boolean;
  map_id?: string;
  map_naam?: string;
  bestand_id?: string;
  bestand_naam?: string;
  /** De titel van een open venster (dialoog) */
  venster?: string;
  selectie?: { naam: string; id?: string }[];
  geselecteerde_tekst?: string;
  /** Wat de pagina van de server laadde, als korte regels (capture.ts) */
  gegevens?: string;
  tekst?: string;
  /** De namen van alle onderdelen (pages.ts), voor ga_naar */
  onderdelen?: string[];
}
