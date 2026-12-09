"""List the Google Sheets MCP server's tools (spec 03 §5.1). The first run opens a browser
for Google sign-in.

Usage: just mcp-tools [--verbose] [--json] [--read]   (just read-sheet = --read)
"""

import argparse
import asyncio
import json
import sys

from product_intel.config import get_settings
from product_intel.errors import ToolError
from product_intel.integrations.google_sheets_mcp import (
    SERVER_NAME,
    McpSheetPairSource,
    build_mcp_client,
    describe_mcp_failure,
    resolve_read_tool,
    schema_properties,
)


async def run(as_json: bool, read: bool, verbose: bool) -> int:
    settings = get_settings()
    print(f"Connecting to {settings.google_sheets_mcp_url} ...")
    client = await asyncio.to_thread(build_mcp_client, settings)
    try:
        tools = await client.get_tools(server_name=SERVER_NAME)
    except Exception as exc:
        raise describe_mcp_failure(exc, settings) from exc

    if as_json:
        out = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.args_schema
                if isinstance(t.args_schema, dict)
                else {"properties": schema_properties(t)},
            }
            for t in tools
        ]
        print(json.dumps(out, indent=2))
    elif verbose:
        for t in tools:
            print(f"\n## {t.name}\n{(t.description or '').strip()}")
            for name, prop in schema_properties(t).items():
                print(f"  - {name}: {prop.get('type', '?')}  {prop.get('description', '')[:100]}")
        print()
    print(f"Server tools ({len(tools)}): {', '.join(t.name for t in tools)}")

    try:
        chosen = resolve_read_tool(tools, settings.google_sheets_mcp_read_tool)
        print(f"Read tool: {chosen.name}")
    except ToolError as exc:
        print(f"Read tool: none ({exc.message} {exc.hint})")

    if read:
        print(f"Reading worksheet {settings.google_sheets_worksheet!r} ...")
        result = await McpSheetPairSource(settings).get_pairs()
        print(f"\nValid pairs ({len(result.pairs)}):")
        for p in result.pairs:
            print(f"  row {p.row_number}: {p.product_id_1}  vs  {p.product_id_2}")
        if result.invalid_rows:
            print(f"Invalid rows ({len(result.invalid_rows)}):")
            for r in result.invalid_rows:
                print(f"  row {r.row_number}: {r.reason}  {r.raw_values}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the raw tool schemas as JSON")
    parser.add_argument("--read", action="store_true", help="also read the configured sheet")
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="print each tool's description and arguments"
    )
    args = parser.parse_args()
    try:
        return asyncio.run(run(args.json, args.read, args.verbose))
    except ToolError as exc:
        sys.stdout.flush()  # keep the error after the progress lines
        print(f"\nERROR {exc.code}: {exc.message}\n{exc.hint or ''}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
