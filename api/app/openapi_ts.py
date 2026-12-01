"""TypeScript-types uit de OpenAPI-spec van de API (stappenplan fase 2: "de OpenAPI-spec genereert
een werkende TypeScript-client"). Eigen generator, alleen de standaardbibliotheek: geen
openapi-generator of openapi-typescript (zo weinig mogelijk kant-en-klare tools).

    uv run python -m app.openapi_ts uit.ts            # uit de app zelf
    uv run python -m app.openapi_ts uit.ts --spec openapi.json

Wat eruit komt:
- per schema van components een type (interface of alias), met dezelfde naam;
- Paths: per pad en methode de parameters (path, query), de body en het antwoord;
- request(): een kleine fetch rond Paths, zodat pad, parameters, body en antwoord getypeerd zijn.

Het bestand komt niet in de repo (elke wijziging aan de API zou het dan moeten bijwerken); CI
maakt het en controleert het met tsc --strict (tests/test_openapi_ts.py en de e2e-job).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
_IDENT = re.compile(r"[^A-Za-z0-9_]")
_PLAIN_KEY = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def type_name(name: str) -> str:
    """Een geldige TypeScript-naam voor een schema (FastAPI maakt soms namen met - of .)."""
    out = _IDENT.sub("_", name)
    return out if not out[:1].isdigit() else f"_{out}"


def _key(name: str) -> str:
    return name if _PLAIN_KEY.match(name) else json.dumps(name)


def _literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _union(parts: list[str]) -> str:
    seen: list[str] = []
    for p in parts:
        if p not in seen:
            seen.append(p)
    if not seen:
        return "never"
    if "unknown" in seen:
        return "unknown"
    return seen[0] if len(seen) == 1 else " | ".join(_wrap(p) for p in seen)


def _wrap(t: str) -> str:
    """Haakjes om een samengesteld type waar dat nodig is (in een unie of voor [])."""
    return f"({t})" if (" | " in t or " & " in t) and not t.startswith("{") else t


def ts_type(schema: Any, indent: str = "") -> str:
    """Het TypeScript-type van een JSON Schema (OpenAPI 3.1)."""
    if schema is True or schema == {}:
        return "unknown"
    if schema is False:
        return "never"
    if not isinstance(schema, dict):
        return "unknown"
    if "$ref" in schema:
        return type_name(schema["$ref"].rsplit("/", 1)[-1])
    if "const" in schema:
        return _literal(schema["const"])
    if "enum" in schema:
        return _union([_literal(v) for v in schema["enum"]])
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return _union([ts_type(s, indent) for s in schema[key]])
    if "allOf" in schema:
        parts = [ts_type(s, indent) for s in schema["allOf"]]
        return parts[0] if len(parts) == 1 else " & ".join(_wrap(p) for p in parts)
    kind = schema.get("type")
    if isinstance(kind, list):
        return _union([ts_type({**schema, "type": k}, indent) for k in kind])
    if kind == "string":
        return "Blob" if schema.get("format") == "binary" else "string"
    if kind in ("integer", "number"):
        return "number"
    if kind == "boolean":
        return "boolean"
    if kind == "null":
        return "null"
    if kind == "array":
        if "prefixItems" in schema:
            return "[" + ", ".join(ts_type(s, indent) for s in schema["prefixItems"]) + "]"
        return f"{_wrap(ts_type(schema.get('items', {}), indent))}[]"
    if kind == "object" or "properties" in schema or "additionalProperties" in schema:
        return _object(schema, indent)
    return "unknown"


def _refs(node: Any, schemas: dict[str, Any], seen: set[str]) -> set[str]:
    """Alle schema's die node (via $ref, ook diep) gebruikt."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            if name not in seen:
                seen.add(name)
                _refs(schemas.get(name), schemas, seen)
        for value in node.values():
            _refs(value, schemas, seen)
    elif isinstance(node, list):
        for value in node:
            _refs(value, schemas, seen)
    return seen


def output_only(spec: dict[str, Any]) -> set[str]:
    """De schema's die alleen in antwoorden voorkomen. Pydantic zet in een antwoord elk veld,
    ook een met een standaardwaarde (de API gebruikt nergens exclude_none of exclude_unset
    voor een antwoord); de spec noemt zo'n veld toch niet verplicht. Voor deze schema's maakt
    de generator elk veld verplicht, zodat de client geen undefined hoeft te verwachten."""
    schemas = spec.get("components", {}).get("schemas", {})
    inputs: set[str] = set()
    outputs: set[str] = set()
    for item in spec.get("paths", {}).values():
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            _refs(op.get("parameters", []), schemas, inputs)
            _refs(op.get("requestBody", {}), schemas, inputs)
            _refs(op.get("responses", {}), schemas, outputs)
    return outputs - inputs


def _object(schema: dict[str, Any], indent: str) -> str:
    props: dict[str, Any] = schema.get("properties", {})
    extra = schema.get("additionalProperties")
    if not props:
        if extra is None or extra is True:
            return "Record<string, unknown>"
        if extra is False:
            return "Record<string, never>"
        return f"Record<string, {ts_type(extra, indent)}>"
    required = set(schema.get("required", []))
    inner = indent + "  "
    lines = ["{"]
    for name, sub in props.items():
        opt = "" if name in required else "?"
        lines.append(f"{inner}{_key(name)}{opt}: {ts_type(sub, inner)};")
    if extra not in (None, False):
        value = "unknown" if extra is True else ts_type(extra, inner)
        lines.append(f"{inner}[key: string]: {value} | undefined;")
    lines.append(f"{indent}}}")
    return "\n".join(lines)


def _declaration(name: str, schema: dict[str, Any], output: bool = False) -> str:
    doc = schema.get("description") or schema.get("title")
    head = f"/** {_comment(doc)} */\n" if doc and doc != name else ""
    if output and "properties" in schema:
        schema = {**schema, "required": list(schema["properties"])}
    body = ts_type(schema)
    if body.startswith("{"):
        return f"{head}export interface {type_name(name)} {body}"
    return f"{head}export type {type_name(name)} = {body};"


def _comment(text: str) -> str:
    return " ".join(str(text).split()).replace("*/", "*\\/")


def _params(op: dict[str, Any], where: str, indent: str) -> str:
    params = [p for p in op.get("parameters", []) if p.get("in") == where]
    if not params:
        return "never" if where == "path" else "Record<string, never>"
    return _object(
        {
            "properties": {p["name"]: p.get("schema", {}) for p in params},
            "required": [p["name"] for p in params if p.get("required")],
        },
        indent,
    )


def _body(op: dict[str, Any]) -> str:
    content = (op.get("requestBody") or {}).get("content") or {}
    if not content:
        return "never"
    if "application/json" in content:
        return ts_type(content["application/json"].get("schema", {}), "      ")
    if "multipart/form-data" in content or "application/x-www-form-urlencoded" in content:
        return "FormData"
    return "Blob"


def _response(op: dict[str, Any]) -> str:
    for code in sorted(op.get("responses", {})):
        if not code.startswith("2"):
            continue
        content = op["responses"][code].get("content") or {}
        if code == "204" or not content:
            return "void"
        if "application/json" in content:
            return ts_type(content["application/json"].get("schema", {}), "      ")
        return "Blob"
    return "unknown"


def _paths(spec: dict[str, Any]) -> str:
    lines = ["export interface Paths {"]
    for path, item in spec.get("paths", {}).items():
        lines.append(f"  {json.dumps(path)}: {{")
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            if op.get("summary"):
                lines.append(f"    /** {_comment(op['summary'])} */")
            lines.append(f"    {method}: {{")
            lines.append(f"      path: {_params(op, 'path', '      ')};")
            lines.append(f"      query: {_params(op, 'query', '      ')};")
            lines.append(f"      body: {_body(op)};")
            lines.append(f"      response: {_response(op)};")
            lines.append("    };")
        lines.append("  };")
    lines.append("}")
    return "\n".join(lines)


CLIENT = """
export type Method = "get" | "put" | "post" | "delete" | "patch" | "head" | "options";
type Op<P extends keyof Paths, M> = M extends keyof Paths[P] ? Paths[P][M] : never;
type Field<O, K extends string> = O extends Record<K, infer T> ? T : never;

export type RequestOptions<P extends keyof Paths, M extends keyof Paths[P]> = {
  path?: Field<Op<P, M>, "path">;
  query?: Field<Op<P, M>, "query">;
  body?: Field<Op<P, M>, "body">;
  headers?: Record<string, string>;
  signal?: AbortSignal;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
  ) {
    super(`HTTP ${status}`);
  }
}

/** Een verzoek naar de API: pad, parameters, body en antwoord volgen de spec. base is het adres
 * van de server (bv. "https://media.example.org"), token het toegangstoken (Bearer). */
export async function request<P extends keyof Paths, M extends Method & keyof Paths[P]>(
  base: string,
  token: string | null,
  method: M,
  path: P,
  options: RequestOptions<P, M> = {},
): Promise<Field<Op<P, M>, "response">> {
  let url = String(path);
  const values = (options.path ?? {}) as Record<string, unknown>;
  for (const [name, value] of Object.entries(values)) {
    url = url.replace(`{${name}}`, encodeURIComponent(String(value)));
  }
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries((options.query ?? {}) as Record<string, unknown>)) {
    if (value === undefined || value === null) continue;
    for (const one of Array.isArray(value) ? value : [value]) query.append(name, String(one));
  }
  const qs = query.toString();
  const headers: Record<string, string> = { ...(options.headers ?? {}) };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let body: BodyInit | undefined;
  const given = options.body as unknown;
  if (given instanceof FormData || given instanceof Blob) {
    body = given;
  } else if (given !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(given);
  }
  const res = await fetch(base.replace(/\\/$/, "") + url + (qs ? `?${qs}` : ""), {
    method: method.toUpperCase(),
    headers,
    body,
    signal: options.signal,
  });
  const type = res.headers.get("Content-Type") ?? "";
  if (!res.ok) {
    throw new ApiError(res.status, type.includes("json") ? await res.json() : await res.text());
  }
  if (res.status === 204) return undefined as Field<Op<P, M>, "response">;
  return (type.includes("json") ? await res.json() : await res.blob()) as Field<
    Op<P, M>,
    "response"
  >;
}
"""


def generate(spec: dict[str, Any]) -> str:
    info = spec.get("info", {})
    out = [
        "// Gemaakt door api/app/openapi_ts.py uit de OpenAPI-spec "
        f"({_comment(info.get('title', ''))} {_comment(info.get('version', ''))}).",
        "// Niet met de hand bewerken: opnieuw maken met python -m app.openapi_ts.",
        "/* eslint-disable */",
        "",
    ]
    only_out = output_only(spec)
    for name, schema in spec.get("components", {}).get("schemas", {}).items():
        out.append(_declaration(name, schema, name in only_out))
        out.append("")
    out.append(_paths(spec))
    out.append(CLIENT)
    return "\n".join(out)


def app_spec() -> dict[str, Any]:
    from app.main import app

    return app.openapi()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("uit", type=Path, help="het .ts-bestand")
    parser.add_argument("--spec", type=Path, help="een openapi.json (anders uit de app)")
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text()) if args.spec else app_spec()
    args.uit.write_text(generate(spec), encoding="utf-8")
    print(f"{args.uit}: {len(spec.get('components', {}).get('schemas', {}))} types, "
          f"{len(spec.get('paths', {}))} paden")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
