"""De eigen TypeScript-generator (app/openapi_ts.py): de vertaling van JSON Schema, en de hele
spec van de app door tsc --strict (als tsc er is: web/node_modules, zoals in CI)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.openapi_ts import app_spec, generate, output_only, ts_type, type_name

TSC = Path(__file__).resolve().parents[2] / "web" / "node_modules" / ".bin" / "tsc"


def test_eenvoudige_types():
    assert ts_type({"type": "string"}) == "string"
    assert ts_type({"type": "string", "format": "binary"}) == "Blob"
    assert ts_type({"type": "integer"}) == "number"
    assert ts_type({"anyOf": [{"type": "string"}, {"type": "null"}]}) == "string | null"
    assert ts_type({"type": ["string", "null"]}) == "string | null"
    assert ts_type({"enum": ["a", "b"]}) == '"a" | "b"'
    assert ts_type({"const": 3}) == "3"
    assert ts_type({}) == "unknown"
    assert ts_type({"$ref": "#/components/schemas/Body_upload-x"}) == "Body_upload_x"


def test_lijsten_en_objecten():
    assert ts_type(
        {"type": "array", "items": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}
    ) == ("(number | null)[]")
    assert ts_type({"type": "array", "prefixItems": [{"type": "number"}, {"type": "number"}]}) == (
        "[number, number]"
    )
    assert ts_type({"type": "object", "additionalProperties": {"type": "integer"}}) == (
        "Record<string, number>"
    )
    obj = ts_type(
        {"type": "object", "properties": {"a": {"type": "string"}, "b-c": {}}, "required": ["a"]}
    )
    assert "a: string;" in obj and '"b-c"?: unknown;' in obj


def test_namen():
    assert type_name("Body_upload_api_v1_files__node_id__put") == (
        "Body_upload_api_v1_files__node_id__put"
    )
    assert type_name("app.x.Y-Input") == "app_x_Y_Input"
    assert type_name("1x") == "_1x"


def test_alleen_in_antwoorden_wordt_alles_verplicht():
    spec = {
        "paths": {
            "/a": {
                "get": {"responses": {"200": {"content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Uit"}}}}}},
                "post": {
                    "requestBody": {"content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/In"}}}},
                    "responses": {"200": {"content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/In"}}}}},
                },
            }
        },
        "components": {"schemas": {
            "Uit": {"type": "object", "properties": {"n": {"type": "integer", "default": 0},
                                                     "d": {"$ref": "#/components/schemas/Diep"}}},
            "Diep": {"type": "object", "properties": {"x": {"type": "string", "default": ""}}},
            "In": {"type": "object", "properties": {"n": {"type": "integer", "default": 0}}},
        }},
    }  # fmt: skip
    assert output_only(spec) == {"Uit", "Diep"}
    ts = generate(spec)
    assert "export interface Uit {\n  n: number;" in ts
    assert "export interface Diep {\n  x: string;" in ts
    assert "export interface In {\n  n?: number;" in ts


@pytest.mark.skipif(
    not TSC.exists() or not shutil.which("node"), reason="geen tsc (web/node_modules)"
)
def test_de_spec_van_de_app_door_tsc(tmp_path):
    (tmp_path / "platform.ts").write_text(generate(app_spec()))
    (tmp_path / "gebruik.ts").write_text(
        'import { request } from "./platform";\n'
        "export async function f(): Promise<number> {\n"
        '  const l = await request("http://x", "t", "get", "/api/v1/files/{node_id}/children",\n'
        '    { path: { node_id: "a" }, query: { limit: 10 } });\n'
        "  // @ts-expect-error een veld dat niet bestaat\n"
        "  l.bestaatniet;\n"
        "  return l.total + l.children.length;\n"
        "}\n"
    )
    r = subprocess.run(
        [str(TSC), "--noEmit", "--strict", "--target", "es2022", "--lib", "es2022,dom",
         "--module", "es2022", "--moduleResolution", "bundler", "--skipLibCheck",
         "gebruik.ts", "platform.ts"],
        cwd=tmp_path, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
