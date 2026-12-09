"""GS-03: a real read of the demo sheet. Opt-in: `just test -m network`.

Needs GOOGLE_SHEETS_SPREADSHEET_ID and a saved OAuth token (run `just mcp-tools` first).
"""

import pytest

from product_intel.config import get_settings
from product_intel.integrations.google_sheets_mcp import McpSheetPairSource

pytestmark = pytest.mark.network


async def test_demo_sheet_returns_pairs():
    if not get_settings().google_sheets_spreadsheet_id:
        pytest.skip("GOOGLE_SHEETS_SPREADSHEET_ID is not set")
    result = await McpSheetPairSource().get_pairs()
    assert result.pairs, f"no valid pairs; invalid rows: {result.invalid_rows}"
    for pair in result.pairs:
        assert len(pair.product_id_1) == len(pair.product_id_2) == 10
