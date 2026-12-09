"""Make a comparison PDF for two products, with the rule-based summary (no LLM needed).

Usage: just report B098FH5P3C B09CGB6VRR [--currency COP]
"""

import argparse
import sys

from product_intel.errors import ToolError
from product_intel.tools.comparison_pdf import make_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("product_id_1")
    parser.add_argument("product_id_2")
    parser.add_argument("--currency", help="also show prices in this currency, e.g. COP")
    args = parser.parse_args()
    try:
        result, _ = make_report(
            args.product_id_1.strip().upper(),
            args.product_id_2.strip().upper(),
            currency=args.currency.upper() if args.currency else None,
        )
    except ToolError as exc:
        print(f"ERROR {exc.code}: {exc.message}\n{exc.hint or ''}", file=sys.stderr)
        return 1
    for warning in result.warnings:
        print(f"warning: {warning}")
    print(f"PDF: {result.pdf_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
