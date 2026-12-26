#!/usr/bin/env python3
"""
Writes the MCP server's tools into template.yaml, as AgentCore Gateway needs the list when it is deployed. Run it after
changing a tool in ../sg_mcp.py. The tests check that it has been.
"""
import asyncio
import json
import logging
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent)]

from sg_mcp import make_server  # noqa: E402

TEMPLATE = HERE / "template.yaml"
INDENT = " " * 16


def convert(schema):
    """AgentCore's schemas have a type, description, properties, items and required, and nothing else. The function checks
    the rest (allowed values, limits) itself, and the descriptions mention it."""
    if "anyOf" in schema:                   # an optional value: its type or null
        kind = next(s for s in schema["anyOf"] if s.get("type") != "null")
        schema = {**kind, **{k: v for k, v in schema.items() if k != "anyOf"}}
    out = {"Type": schema["type"]}
    text = schema.get("description", "")
    if "enum" in schema:
        text = f"{text} (one of: {', '.join(str(v) for v in schema['enum'])})".strip()
    if schema.get("default") is not None:
        text = f"{text}. Default: {schema['default']}"
    if text:
        out["Description"] = text
    if schema["type"] == "object":
        out["Properties"] = {k: convert(v) for k, v in schema.get("properties", {}).items()}
        if schema.get("required"):
            out["Required"] = schema["required"]
    return out


def tools():
    listed = asyncio.run(make_server(None).list_tools())
    return [{"Name": t.name, "Description": " ".join(t.description.split()), "InputSchema": convert(t.input_schema)} for t in listed]


def fill(template):
    lines = "".join(f"{INDENT}- {json.dumps(t)}\n" for t in tools())
    return re.sub(r"(# <tools>\n).*?( *# </tools>)", lambda m: m[1] + lines + m[2], template, flags=re.S)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    TEMPLATE.write_text(fill(TEMPLATE.read_text(encoding="utf-8")), encoding="utf-8")
    logging.info(f"Wrote {len(tools())} tools into {TEMPLATE}")


if __name__ == "__main__":
    main()
