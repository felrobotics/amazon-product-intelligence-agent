# Spec 03 — Google Sheets MCP Integration

Draft refs: §3. Roadmap: Phase 2.

## 1. Goal

Read comparison pairs from a Google Sheet through Google's hosted Sheets MCP server, and give
the agent **one** simple tool, `get_product_comparison_pairs`. The LLM never sees the raw
Sheets MCP tools.

## 2. The spreadsheet contract

| Item | Value |
| ---- | ----- |
| Spreadsheet name | `Amazon Product Comparisons` (for people only; the code uses the ID) |
| Spreadsheet ID | `GOOGLE_SHEETS_SPREADSHEET_ID` |
| Worksheet | `GOOGLE_SHEETS_WORKSHEET`, default `Comparisons` |
| Range read | `'{worksheet}'!A1:B` |
| Row 1 | Header, exactly `product_id_1`, `product_id_2` (case-insensitive, trimmed) |
| Rows 2+ | One comparison per row |

Extra columns to the right are ignored. The sheet is never written to (read-only scope).

## 3. Output models (`models.py`)

```python
class ComparisonPair(BaseModel):
    row_number: int  # sheet row, 1-based; the first data row is 2
    product_id_1: str  # normalised: stripped, uppercased
    product_id_2: str


class InvalidRow(BaseModel):
    row_number: int
    raw_values: list[str]
    reason: Literal["missing_id", "invalid_id_format", "same_product"]


class ComparisonPairsResult(BaseModel):
    spreadsheet_id: str
    worksheet: str
    pairs: list[ComparisonPair]
    invalid_rows: list[InvalidRow]
```

### Validation rules (applied in order to each row after the header)

1. A row whose cells are all empty is skipped silently. It is not reported.
2. One ID empty → `missing_id`.
3. An ID not matching `^[A-Z0-9]{10}$` after normalising → `invalid_id_format`.
4. Both IDs the same → `same_product`.
5. Otherwise the row is a `ComparisonPair`. Duplicate pairs are kept. Each row is independent (draft §3.2).

A wrong or missing header raises `ToolError(SHEET_FORMAT)`, and the message shows the header
it actually found.

## 4. Authentication (`integrations/google_oauth.py`)

```python
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

def get_access_token() -> str
```

- Load cached credentials from `GOOGLE_OAUTH_TOKEN_PATH`. Refresh them if expired (`google.auth.transport.requests.Request`).
- If there is no token or the refresh fails, run `InstalledAppFlow.from_client_secrets_file(GOOGLE_OAUTH_CLIENT_SECRETS_PATH, SCOPES).run_local_server(port=0)` and save the token with file mode `600`.
- A missing client-secrets file raises `ToolError(CONFIG_MISSING)` with setup steps: create a GCP project, enable the Sheets API and the Sheets MCP API if listed, create an OAuth client of type *Desktop app*, and download the JSON to `.secrets/google_client_secret.json`.
- The interactive browser flow only runs from the CLI (`just mcp-tools` or the first `just run`). Inside tests it is always mocked.

If Q-02 shows that the endpoint needs other scopes, update `SCOPES` here.

## 5. MCP client (`integrations/google_sheets_mcp.py`)

```python
def build_mcp_client() -> MultiServerMCPClient:
    return MultiServerMCPClient(
        {
            "google_sheets": {
                "transport": "streamable_http",
                "url": settings.google_sheets_mcp_url,
                "headers": {"Authorization": f"Bearer {get_access_token()}"},
            }
        }
    )
```

Create the client per call. It is cheap, and this keeps the token fresh.

### 5.1 Tool discovery (Q-01)

The exact tool names on Google's server are not fixed in this spec. Handle that as follows:

- `scripts/list_mcp_tools.py` (`just mcp-tools`) connects, lists every tool with its name, description and input JSON schema, and prints them. Run it once in Phase 2 and **record the result in an appendix at the end of this spec**.
- `resolve_read_tool(tools) -> BaseTool`: if `GOOGLE_SHEETS_MCP_READ_TOOL` is set, use the tool with that name. Otherwise pick the first tool whose name contains `values` and `get` or `read`, in that order. If none matches, raise `ToolError(MCP_ERROR)` and list the available names.
- `call_read_values(tool, spreadsheet_id, range_) -> list[list[str]]` builds the arguments from the tool's input schema. Accept the common key names (`spreadsheetId`/`spreadsheet_id`, `range`/`ranges`). It normalises the response (a JSON string or a structured result) into rows of strings. This function is the **only** place that knows the server's argument and response shape.

### 5.2 The wrapper

```python
class PairSource(Protocol):
    async def get_pairs(self) -> ComparisonPairsResult: ...

class McpSheetPairSource(PairSource): ...          # real implementation
class StaticPairSource(PairSource): ...            # tests and offline demos: fed a list[list[str]]

def parse_pairs(values: list[list[str]], *, spreadsheet_id: str, worksheet: str) -> ComparisonPairsResult
```

`parse_pairs` is pure and holds every rule from §3. Both sources call it.

### 5.3 The LangChain tool

```python
class GetComparisonPairsInput(BaseModel):
    currency: str | None = Field(
        None, description="Optional ISO 4217 code to show prices in, e.g. 'COP'."
    )


@tool(
    "get_product_comparison_pairs",
    args_schema=GetComparisonPairsInput,
    response_format="content_and_artifact",
)
async def get_product_comparison_pairs(currency: str | None = None) -> tuple[str, dict]: ...
```

- **content** (what the LLM sees): a short summary, e.g. `"Loaded 3 valid pairs (1 invalid row: row 5 missing_id). Reports will be generated automatically."`
- **artifact** (what the graph reads, spec 08): `{"pairs_result": ComparisonPairsResult.model_dump(), "currency": currency}`.
- The source is injectable (a module-level `get_pair_source()` function that tests override), so the tool can run against `StaticPairSource`.
- If `GOOGLE_SHEETS_SPREADSHEET_ID` is not set → `CONFIG_MISSING`. Network, auth or MCP failures → `MCP_ERROR`, using the error conventions of spec 04.

Tool description (shown to the LLM):

> Reads the configured Google Sheet of product ID pairs and starts the batch comparison: one PDF
> report per row is generated automatically. Use when the user asks to compare the products in
> the spreadsheet / Google Sheet. Call it alone, not together with other tools.

## Acceptance criteria

- **GS-01** `just mcp-tools` lists the server tools after one OAuth consent. The output is recorded in the appendix.
- **GS-02** `parse_pairs` has unit tests for: a valid sheet, a bad header, empty rows, a missing ID, a bad format, the same product twice, lowercase IDs with spaces (normalised), and extra columns.
- **GS-03** A real run against the demo sheet returns the expected pairs (`network` marker).
- **GS-04** The secrets in `.secrets/` are gitignored, and the token file has mode `600`.
- **GS-05** With `GOOGLE_SHEETS_SPREADSHEET_ID` unset, the tool returns a `CONFIG_MISSING` error and does not raise.

## Appendix A — Discovered MCP tools

Recorded 2026-12-09 from `tools/list` on `https://sheetsmcp.googleapis.com/mcp/v1`. Listing the
tools works without a token. Calling them needs the OAuth bearer token.

| Tool | Arguments (required in **bold**) | Read-only |
| ---- | -------------------------------- | --------- |
| `get_values` | **`spreadsheetId`**, **`range`** | yes |
| `get_spreadsheet` | **`spreadsheetId`**, `ranges`, `includeGridData`, `commentsIncluded`, `fields` | yes |
| `update_spreadsheet` | **`spreadsheetId`**, **`requests`**, `writeControl` | no |
| `update_values` | **`spreadsheetId`**, **`range`**, **`values`** | no |
| `update_formulas` | **`spreadsheetId`**, **`range`**, **`formulas`** | no |
| `insert_dimension` | **`spreadsheetId`**, **`sheetId`**, **`dimension`**, **`startIndex`**, **`endIndex`**, `inheritFromBefore` | no |
| `copy_sheet_to_another_spreadsheet` | **`spreadsheetId`**, **`sheetId`**, **`destinationSpreadsheetId`** | no |
| `batch_clear_values` | **`spreadsheetId`**, **`ranges`** | no |
| `append_values` | **`spreadsheetId`**, **`range`**, **`values`** | no |

**Read tool:** `get_values`, which wraps REST `spreadsheets.values.get`. `resolve_read_tool` picks
it automatically, so `GOOGLE_SHEETS_MCP_READ_TOOL` can stay empty.

**Output:** a `ValueRange` (declared `outputSchema`) delivered as MCP `structuredContent`:
`{"range": "'Comparisons'!A1:B1000", "values": [["product_id_1", "product_id_2"], [...]]}`.
Trailing empty rows and columns are left out, and an empty range has no `values` key at all.
`normalise_values` handles both cases.

**Errors seen on the first real run (2026-12-09):**
- HTTP 403 on every call when the *Sheets MCP API* (`sheetsmcp.googleapis.com`) is not enabled in
  the OAuth client's GCP project. This is separate from the Google Sheets API. The reason is only
  in the response body; the client reports it with a link to enable the API.
- `Unable to parse range: 'Comparisons'!A1:B` when the tab does not exist. It is reported as
  `SHEET_FORMAT` with the existing tab names, read through `get_spreadsheet`. That tool wraps the
  `Spreadsheet` object in `structuredContent.content`, unlike `get_values`.

The write tools are never exposed to the LLM. The OAuth scope is read-only, so they would fail
anyway.

Q-02 answered: a user token from the installed-app flow (*Desktop app* client,
`spreadsheets.readonly`) is accepted. GS-01 and GS-03 passed on 2026-12-09.
