# Acceptance matrix

Every acceptance criterion in specs 01–08 and the evidence that it passes (spec 09 §6).
`tests/test_acceptance_matrix.py` checks that every criterion ID in the specs appears here and
that every test named here exists.

How each criterion is checked:

- **offline**: runs in `just test`, with no network access.
- **latex**: runs in `just test` and skips itself when `latexmk` is not installed.
- **live**: needs real keys and the full database: `just test-live`.
- **manual**: checked by hand; the date and output are recorded in the linked spec.

## Spec 01: environment and setup

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| ENV-01 | `just setup` installs Python 3.13 from `uv.lock` | `tests/test_setup.py::test_env01_python_313_and_a_lockfile` | offline |
| ENV-02 | `import product_intel` works | `tests/test_setup.py::test_env02_package_imports_in_a_fresh_interpreter` | offline |
| ENV-03 | `just lint` and `just test` pass | `tests/test_setup.py::test_env03_lint_is_clean` (plus the test run itself) | offline |
| ENV-04 | `.env`, `.venv`, `.secrets`, the database are gitignored | `tests/test_setup.py::test_env04_secrets_and_data_are_git_ignored` | offline |
| ENV-05 | The config loads from `.env.example` alone | `tests/test_config.py::test_settings_load_from_env_example_without_secrets` | offline |
| ENV-06 | `just download`: downloads, skips a second time, exits 2 without credentials | `tests/test_download.py` | offline |

## Spec 02: data and database

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| DB-01 | `just inspect` writes a profile whose columns match the spec | `tests/unit/test_profiling.py::test_db01_profile_columns_match_the_spec_and_checks_are_counted`, `tests/unit/test_profiling.py::test_db01_script_writes_the_profile_and_never_the_database` | offline |
| DB-02 | Full build in under 5 minutes; no overwrite without `--force` | `tests/db/test_database.py::test_build_refuses_to_overwrite_without_force`. The full build of 1,426,336 products takes about 35 s (spec 02, "Results on the full dataset"). | offline + manual |
| DB-03 | `just validate-db` passes every check | `tests/db/test_database.py::test_validation_passes_on_fixture_db`, `tests/db/test_database.py::test_validation_detects_count_mismatch`. Also 9/9 checks pass on the full database (spec 02, "Results on the full dataset"). | offline + manual |
| DB-04 | Unit tests for every cleaning rule and at least 10 brand titles | `tests/unit/test_clean.py` | offline |
| DB-05 | An interrupted build leaves no half-written database | `tests/db/test_database.py::test_interrupted_build_leaves_no_database` | offline |
| DB-06 | Read-only connections reject writes | `tests/db/test_database.py::test_readonly_connection_rejects_writes` | offline |

## Spec 03: Google Sheets MCP

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| GS-01 | `just mcp-tools` lists the server tools after one consent | Output recorded in spec 03, Appendix A (2026-12-09) | manual |
| GS-02 | `parse_pairs` covers every sheet rule | `tests/unit/test_parse_pairs.py` | offline |
| GS-03 | A real read of the demo sheet returns the expected pairs | `tests/live/test_sheets_live.py` | live |
| GS-04 | Secrets are gitignored and the token file has mode 600 | `tests/integrations/test_google_oauth.py`, `tests/test_setup.py::test_env04_secrets_and_data_are_git_ignored` | offline |
| GS-05 | No spreadsheet ID gives `CONFIG_MISSING`, not a crash | `tests/tools/test_comparison_pairs_tool.py::test_unset_spreadsheet_id_returns_config_missing` | offline |

## Spec 04: tool conventions

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| TC-01 | Every tool argument has a description | `tests/tools/test_tool_contract.py` | offline |
| TC-02 | Invalid input gives `INVALID_INPUT` and never raises, for every tool | `tests/tools/test_tool_contract.py` | offline |
| TC-03 | `resolve_category`: exact, partial, ambiguous, missing | `tests/tools/test_product_search.py` (resolve_category section) | offline |
| TC-04 | `bayesian_rating` and `value_score` with values worked out by hand | `tests/unit/test_scoring.py` | offline |

## Spec 05: core tools

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| CT-01 | `search_products`: filters, sorts, ID lookup, FTS characters, empty input | `tests/tools/test_product_search.py` (search_products section) | offline |
| CT-02 | Search on the full database in under 1 s | `tests/live/test_core_tools_live.py::test_ct02_search_is_fast_on_the_full_database` | live |
| CT-03 | `compare_products`: winner rules, ties, missing product, same ID twice | `tests/tools/test_product_comparison.py` | offline |
| CT-04 | Comparison in another currency with one rate call; still works if the rate fails | `tests/tools/test_product_comparison.py::test_currency_fills_converted_prices_with_one_rate_call`, `tests/tools/test_product_comparison.py::test_currency_failure_still_returns_comparison` | offline |
| CT-05 | `convert_currency` with the API mocked: success, cache, errors | `tests/tools/test_currency_converter.py` | offline |
| CT-06 | `web_search` with Tavily mocked: mapping, snippet cut, missing key | `tests/tools/test_web_search.py` | offline |

## Spec 06: PDF report

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| PDF-01 | `latex_escape` covers every special character, emoji, backslashes | `tests/reporting/test_latex_escape.py` | offline |
| PDF-02 | The rendered `.tex` matches the snapshot | `tests/reporting/test_render_and_images.py::test_render_matches_snapshot` | offline |
| PDF-03 | The PDF compiles with and without images | `tests/reporting/test_compile.py::test_compiles_with_images`, `tests/reporting/test_compile.py::test_compiles_without_images` | latex |
| PDF-04 | Every special character compiles | `tests/reporting/test_compile.py::test_every_special_character_compiles` | latex |
| PDF-05 | A LaTeX error names the log line and leaves no PDF | `tests/reporting/test_compile.py::test_latex_error_reports_the_log_line_and_leaves_no_pdf` | latex |
| PDF-06 | The file name follows the input order | `tests/reporting/test_render_and_images.py::test_file_name_follows_input_order` | offline |

## Spec 07: intelligence tools

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| IT-01 | The recommendation order matches hand-worked scores | `tests/tools/test_intelligence_tools.py::test_it01_order_matches_hand_worked_scores` | offline |
| IT-02 | A 5.0★ product with 2 reviews ranks below 4.6★ with 5,000 | `tests/tools/test_intelligence_tools.py::test_it02_few_reviews_rank_below_many_reviews` | offline |
| IT-03 | A sibling product is in the top 3 and the reference is excluded | `tests/tools/test_intelligence_tools.py::test_it03_sibling_in_top_3_and_reference_excluded` | offline |
| IT-04 | Similar products in under 3 s cold and 0.5 s warm on the full database | `tests/live/test_core_tools_live.py::test_it04_similar_products_speed_on_the_full_database` | live |
| IT-05 | Statistics match pandas; the `group_by=brand` guard works | `tests/tools/test_intelligence_tools.py::test_it05_statistics_match_pandas`, `tests/tools/test_intelligence_tools.py::test_it05_group_by_brand_guard` | offline |
| IT-06 | Each data-quality check counts the right products | `tests/tools/test_intelligence_tools.py::test_it06_each_check` | offline |

## Spec 08: agent graph

| ID | Criterion | Evidence | Kind |
| -- | --------- | -------- | ---- |
| AG-01 | The graph compiles and matches the diagram | `tests/graph/test_agent_graph.py::test_ag01_graph_compiles_and_matches_the_diagram` | offline |
| AG-02 | ReAct loop: agent → tools → agent → end | `tests/graph/test_agent_graph.py::test_ag02_react_loop_agent_tools_agent_end` | offline |
| AG-03 | The sheet batch runs every row with one agent call | `tests/graph/test_agent_graph.py::test_ag03_batch_runs_every_row_with_one_agent_call` | offline |
| AG-04 | A failing narrative falls back and still makes the PDF | `tests/graph/test_agent_graph.py::test_ag04_narrative_failure_uses_fallback_and_still_makes_the_pdf` | offline |
| AG-05 | The conversation persists per thread | `tests/graph/test_agent_graph.py::test_ag05_conversation_persists_per_thread` | offline |
| AG-06 | A missing config goes back to the agent | `tests/graph/test_agent_graph.py::test_ag06_config_missing_goes_back_to_the_agent` | offline |
