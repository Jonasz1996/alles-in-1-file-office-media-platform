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
  kind: "api" | "text" | "image" | "navigate";
  confirm: string;
  params: string[];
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
  error: { code: string; message: string } | null;
  queue: { active: number; waiting: number };
  pauses: string[];
  tools: ToolSpec[];
}

export interface ChatImage {
  file_id?: string;
  /** base64-JPEG of een data-URL (een afbeelding van je apparaat of een beeld van de video) */
  data?: string;
  /** Alleen voor het paneel: wat het is */
  label?: string;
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

/** Eén regel uit de stroom van POST /api/v1/assistent/chat (app/assistent.chat). */
export type StreamEvent =
  | { type: "queue"; position: number }
  | { type: "pause"; until: string }
  | { type: "start"; model: string }
  | { type: "wait" }
  | { type: "thinking" }
  | { type: "delta"; text: string }
  | { type: "tool_calls"; calls: ToolCall[] }
  | { type: "done" }
  | { type: "error"; code: string; message: string; [k: string]: unknown };

/** Wat er op de pagina staat (context.ts); de server zet het in de systeemprompt. */
export interface PageContext {
  pad: string;
  titel?: string;
  map_id?: string;
  bestand_id?: string;
  bestand_naam?: string;
  selectie?: string[];
  geselecteerde_tekst?: string;
  tekst?: string;
}
