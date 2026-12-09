"""LangChain tools for the agent (specs 04–07).

LLM_TOOLS keeps the order of spec 04 §1. Tools from later phases are added as they are built.
"""

from langchain_core.tools import BaseTool

from product_intel.tools.comparison_pairs import get_product_comparison_pairs
from product_intel.tools.comparison_pdf import generate_comparison_pdf_tool
from product_intel.tools.currency_converter import convert_currency_tool
from product_intel.tools.product_comparison import compare_products_tool
from product_intel.tools.product_search import search_products_tool
from product_intel.tools.web_search import web_search_tool

LLM_TOOLS: list[BaseTool] = [
    search_products_tool,
    compare_products_tool,
    convert_currency_tool,
    web_search_tool,
    # Phase 5: recommend_products, find_similar_products, analyze_prices, check_data_quality
    generate_comparison_pdf_tool,
    get_product_comparison_pairs,
]

__all__ = ["LLM_TOOLS"]
