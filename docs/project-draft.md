# Amazon Product Intelligence Agent

## LangGraph · MCP · SQLite · Google Sheets · LaTeX · uv · just

**Project type:** AI Agent / Tool Calling / Product Intelligence  
**Programming language:** Python 3.13  
**Package & environment manager:** uv (project-local `.venv`)  
**Task runner:** just (`justfile`, replaces Makefile)  
**Secrets & configuration:** `.env` file (gitignored) and .env.example (with empty credentials) 
**Agent framework:** LangGraph + LangChain  
**LLM integration:** LangChain Chat Models  
**Database:** SQLite 3  
**Dataset:** Amazon Products Dataset 2023 – 1.4M Products  
**External integration:** Google Sheets MCP  
**PDF generation:** LaTeX

> Detailed, buildable specs live in [`docs/specs/`](specs/00-index.md). Where they differ from this draft, the specs win.

---

# 1. Project Overview

The goal of this project is to build an AI-powered Amazon Product Intelligence Agent using LangGraph.

The agent will interact with a local SQLite database containing approximately 1.4 million Amazon products.

Users will be able to:

- Search Amazon products.
- Compare two products.
- Convert product prices into different currencies.
- Search the web for additional product information.
- Find similar products.
- Receive product recommendations.
- Analyze product prices.
- Validate product data.
- Generate professional PDF comparison reports using LaTeX.

The project will also integrate with Google Sheets through the Model Context Protocol (MCP).

A Google Sheet will contain pairs of Amazon product IDs. The agent will read the spreadsheet, retrieve the corresponding products from SQLite, compare them, and generate one PDF report for each pair.

The project will demonstrate:

- LangGraph agent orchestration.
- LLM-based tool selection.
- Custom Python tools.
- Structured tool inputs using Pydantic.
- MCP integration.
- Google Sheets connectivity.
- SQLite database integration.
- External API integration.
- Multi-tool execution.
- Conditional graph routing.
- LaTeX document generation.
- Error handling and conversation state.

# 2. Dataset

## 2.1 Source

We will use the following Kaggle dataset:

**Amazon Products Dataset 2023 – 1.4M Products**

https://www.kaggle.com/datasets/asaniczka/amazon-products-dataset-2023-1-4m-products

The dataset contains two CSV files:

- Products CSV.
- Categories CSV.

We will download both files and convert them into a local SQLite database.

## 2.2 Database Design

We will use two relational tables.

### Table 1: products

Stores the Amazon product catalog.

Fields (verified against the CSV columns `asin, title, imgUrl, productURL, stars, reviews, price, listPrice, category_id, isBestSeller, boughtInLastMonth`). The source has **no description and no brand column**, so `product_description` is dropped and `product_brand` is inferred from the title (spec 02):

| Field                  | Description                             |
| ---------------------- | --------------------------------------- |
| product_id             | Unique product identifier (primary key) |
| product_title          | Product name                            |
| category_id            | Reference to the category               |
| product_price          | Current listed price                    |
| product_original_price | Original/list price, if available       |
| product_rating         | Average customer rating                 |
| product_reviews_count  | Number of reviews                       |
| product_brand          | Brand inferred from the title (approx.) |
| product_url            | Amazon product URL                      |
| product_image_url      | Product image URL, if available         |
| is_best_seller         | Amazon best-seller flag                 |
| bought_in_last_month   | Amazon "bought in past month" label     |

Additional source columns may be preserved when useful.

### Table 2: categories

Stores Amazon product categories.

| Field         | Description                              |
| ------------- | ---------------------------------------- |
| category_id   | Unique category identifier (primary key) |
| category_name | Category name                            |

If the source contains hierarchical category information, we may optionally preserve parent category identifiers.

### 2.3 Database Relationship

Each product belongs to exactly one category.

```text
       CATEGORIES
    -----------------
    category_id (PK)
    category_name
          |
          | 1:N
          |
       PRODUCTS
    -----------------
    product_id (PK)
    product_title
    category_id (FK)
    product_price
    product_rating
    product_reviews_count
    product_brand
    product_url
```

No junction table is required.

### 2.4 Data Import Pipeline

We will create a Python ingestion script that:

1. Reads the CSV files using Pandas.
2. Inspects the original columns and data types.
3. Cleans and normalizes relevant fields.
4. Handles missing and invalid values.
5. Creates the SQLite database.
6. Creates the two relational tables.
7. Imports categories.
8. Imports products.
9. Creates indexes for frequently queried fields.
10. Validates the imported data.

The resulting database will be stored locally:

`data/amazon_products.db`

Because the dataset contains approximately 1.4 million records, batch inserts and appropriate SQLite configurations should be used.

# 3. Google Sheets MCP Integration

## 3.1 Purpose

Google Sheets will serve as the input source for product comparisons.

Users will maintain a Google Sheet containing pairs of Amazon product IDs.

The LangGraph agent will read the spreadsheet using Google's native Google Sheets MCP integration.

We will not use local Excel files or manually implement Google Drive file access.

## 3.2 Google Sheet Structure

Spreadsheet name:

`Amazon Product Comparisons`

Worksheet name:

`Comparisons`

The worksheet will contain only two required columns:

| product_id_1 | product_id_2 |
| ------------ | ------------ |
| B0ABC123     | B0DEF456     |
| B0GHI789     | B0JKL012     |
| B0MNO345     | B0PQR678     |

Each row represents one comparison between two products.

Example:

- Row 1: Compare product B0ABC123 with B0DEF456.
- Row 2: Compare product B0GHI789 with B0JKL012.
- Row 3: Compare product B0MNO345 with B0PQR678.

The agent will process each row independently.

## 3.3 MCP Integration

We will use the official Google Sheets MCP server.

Endpoint:

`https://sheetsmcp.googleapis.com/mcp/v1`

Transport:

Streamable HTTP.

Authentication:

OAuth 2.0.

Official documentation:

https://developers.google.com/workspace/mcp

The MCP integration will expose spreadsheet operations to the LangGraph application.

The initial implementation only requires read access.

The agent needs to retrieve:

- Spreadsheet metadata.
- Worksheet information.
- Cell values.

We will use the MCP tools for these operations rather than implementing Google Sheets API requests manually.

## 3.4 Application-Specific Wrapper

Although MCP exposes multiple spreadsheet operations, we will keep the agent interface simple.

We can introduce a small application-specific wrapper:

`get_product_comparison_pairs`

Its responsibility is to:

1. Access the predefined Google spreadsheet.
2. Read the `Comparisons` worksheet.
3. Retrieve `product_id_1` and `product_id_2`.
4. Validate that both product IDs are present.
5. Return a structured list of comparison pairs.

This wrapper will use the Google Sheets MCP integration.

The LLM does not need to understand the entire Google Sheets API.

# 4. Initial MVP Tools

The initial project will contain nine specialized tools.

## 4.1 Product Search Tool

**Purpose:** Search products in the local SQLite database.

Possible input parameters:

- `query`: Product keywords.
- `category`: Product category.
- `min_price`: Minimum price.
- `max_price`: Maximum price.
- `min_rating`: Minimum rating.
- `brand`: Brand filter.
- `limit`: Maximum number of results.

Example requests:

- Find wireless headphones under $100.
- Show the highest-rated laptops.
- Find Samsung products with ratings above 4 stars.

Implementation:

- SQLite.
- SQL queries.
- Pydantic input schemas.

## 4.2 Currency Converter Tool

**Purpose:** Convert product prices between currencies.

Example requests:

- How much does this product cost in Colombian pesos?
- Convert this laptop price from USD to EUR.
- Compare these two products in COP.

Possible input parameters:

- `amount`: Amount to convert.
- `from_currency`: Original currency.
- `to_currency`: Target currency.

Implementation:

- External exchange-rate API.
- HTTP requests.
- Currency calculations.

## 4.3 Web Search Tool

**Purpose:** Retrieve external product information from the internet.

Example requests:

- Find the latest specifications for this laptop.
- Find the manufacturer's official website.
- Research alternatives to a specific product.

Possible input parameters:

- `query`: Search query.
- `max_results`: Maximum number of results.

Implementation:

- Web search API.
- External information retrieval.
- Structured search results.

## 4.4 Product Comparison Tool

**Purpose:** Compare exactly two products using their Amazon catalog information.

This tool will retrieve and compare product attributes.

Comparison criteria may include:

- Product title.
- Brand.
- Category.
- Price.
- Original price, if available.
- Rating.
- Number of reviews.
- Product specifications, if available.

Example:

"Compare product A and product B. Which one offers better value?"

Possible input parameters:

- `product_id_1`: First product identifier.
- `product_id_2`: Second product identifier.
- `currency`: Optional comparison currency.

Implementation:

- SQLite queries.
- Python data processing.
- Attribute comparison.
- Optional currency conversion.

The tool should return structured comparison data that can be used by the LLM and the PDF generator.

## 4.5 Product Recommendation Engine

**Purpose:** Recommend products based on user preferences.

Example requests:

- Recommend five headphones under $150.
- Find the best-rated products in electronics.
- Recommend products with good ratings and reasonable prices.

Possible input parameters:

- `category`.
- `max_price`.
- `min_rating`.
- `preferred_brand`.
- `required_features`.
- `limit`.

Implementation:

- SQL filtering.
- Python ranking algorithms.
- Weighted scoring.

The initial implementation will use transparent filtering and ranking.

## 4.6 Similar Product Finder

**Purpose:** Find products similar to a reference product.

Example requests:

- Find alternatives to this Logitech keyboard.
- Show products similar to this Samsung monitor.
- Find cheaper alternatives to a laptop.

Possible input parameters:

- `product_id`: Reference product.
- `category`: Optional category.
- `limit`: Number of alternatives.

Implementation:

- Product titles and descriptions.
- Text preprocessing.
- TF-IDF.
- Cosine similarity.

An embedding-based approach may be considered later.

## 4.7 Price Intelligence Tool

**Purpose:** Analyze product prices across categories and brands.

Example requests:

- What is the average price of laptops?
- What is the median price of wireless headphones?
- Show the minimum and maximum prices in a category.
- Compare average prices across brands.

Possible input parameters:

- `category`.
- `brand`.
- `group_by`.
- `statistic`.

Implementation:

- SQL aggregation.
- Python statistical calculations.
- Pandas where appropriate.

## 4.8 Product Data Quality Checker

**Purpose:** Evaluate the quality and consistency of the Amazon dataset.

Example requests:

- How many products have missing prices?
- Find products without ratings.
- Identify duplicate product IDs.
- Find invalid ratings.
- Show products without a valid category.

Possible input parameters:

- `check_type`.
- `category`.
- `limit`.

Implementation:

- SQLite.
- SQL validation queries.
- Python data profiling.

## 4.9 LaTeX PDF Product Comparison Generator

**Purpose:** Generate a professional PDF report comparing exactly two Amazon products.

This tool has one specific responsibility: transform the comparison results into a well-designed PDF document.

It is not a general-purpose PDF report generator.

### Input

The tool will receive:

- Product A information.
- Product B information.
- Comparison attributes.
- Product prices.
- Product ratings.
- Review counts.
- Brand and category information.
- Optional product images.
- Optional currency conversion results.
- AI-generated comparison summary and recommendation.

### PDF Layout

The report will use a two-column layout.

```text
+------------------------------------------+
|          PRODUCT COMPARISON              |
|       AMAZON PRODUCT INTELLIGENCE        |
+--------------------+---------------------+
|      PRODUCT A     |      PRODUCT B      |
|                    |                     |
|     Product Image  |    Product Image    |
|                    |                     |
|      Product Name  |     Product Name    |
|      Brand         |     Brand           |
|      Price         |     Price           |
|      Rating        |     Rating          |
+--------------------+---------------------+
|                                          |
|          SIDE-BY-SIDE COMPARISON         |
|                                          |
| Attribute | Product A | Product B        |
| Price     |           |                  |
| Rating    |           |                  |
| Reviews   |           |                  |
| Brand     |           |                  |
| Category  |           |                  |
|                                          |
+------------------------------------------+
|                                          |
|           AI RECOMMENDATION              |
|                                          |
|  Summary of differences and advantages   |
|                                          |
+------------------------------------------+
```

### PDF Sections

1. Report title and generation date.
2. Product A and Product B side-by-side.
3. Product images, when available.
4. Product attributes.
5. Comparison table.
6. Price comparison.
7. Rating and review comparison.
8. AI-generated summary.
9. Final recommendation.

### Output

One professionally formatted PDF file for each comparison pair.

Example filenames:

- `comparison_B0ABC123_B0DEF456.pdf`
- `comparison_B0GHI789_B0JKL012.pdf`

### Technology

- Python.
- LaTeX.
- PDFLaTeX or LuaLaTeX.
- A reusable LaTeX document template.

The Python tool will populate the template with structured product and comparison data, compile the document, and return the generated PDF path.

# 5. Main Agent Workflow

The main workflow will combine Google Sheets MCP, SQLite, LangGraph, and the comparison tools.

## 5.1 Spreadsheet Comparison Workflow

The process will be:

1. The user asks the agent to compare the products in Google Sheets.
2. LangGraph invokes `get_product_comparison_pairs`.
3. Google Sheets MCP retrieves the spreadsheet values.
4. The application wrapper returns a list of product ID pairs.
5. The agent processes each pair.
6. Product Search retrieves both products from SQLite.
7. Product Comparison calculates the differences.
8. Currency Converter optionally converts prices.
9. The LLM generates the comparison summary.
10. LaTeX PDF Generator creates the PDF.
11. The agent returns the generated reports to the user.

Each spreadsheet row produces one independent comparison and one PDF report.

## 5.2 Workflow Diagram

```text
                 USER
                   |
                   v
            LANGGRAPH AGENT
                   |
                   v
        GOOGLE SHEETS MCP
                   |
                   v
       GET COMPARISON PAIRS
                   |
                   v
          READ GOOGLE SHEET
                   |
                   v
        LOOP THROUGH EACH ROW
                   |
                   v
        EXTRACT TWO PRODUCT IDS
                   |
                   v
          PRODUCT SEARCH
                   |
                   v
        RETRIEVE BOTH PRODUCTS
                   |
                   v
         PRODUCT COMPARISON
                   |
                   v
       OPTIONAL CURRENCY CONVERSION
                   |
                   v
          LLM COMPARISON SUMMARY
                   |
                   v
         LATEX PDF GENERATOR
                   |
                   v
           COMPARISON PDF
```

The implementation may use a dedicated LangGraph node for processing comparison pairs and a controlled loop for iterating over rows.

The PDF generator should only run after both products have been retrieved and comparison data is available.

# 6. LangGraph Architecture

LangGraph will orchestrate the agent and its tools.

The principal components will include:

- **Graph State:** Stores conversation messages, comparison pairs, product information, and execution results.
- **Agent Node:** Invokes the LLM with the available tool definitions.
- **Tool Node:** Executes requested tools.
- **Conditional Routing:** Determines whether the agent should execute tools or finish.
- **Comparison Processing Node:** Processes spreadsheet rows and coordinates product comparisons.
- **PDF Generation Node:** Generates a comparison document for each pair.
- **Final Response:** Returns the results and report locations.

We will distinguish between:

- LLM-selected tools, such as Product Search and Web Search.
- Application-controlled operations, such as iterating through every spreadsheet row and ensuring each pair produces its own PDF.

This avoids unnecessary LLM calls for deterministic operations.

# 7. Technology Stack

| Component               | Technology             |
| ----------------------- | ---------------------- |
| Programming language    | Python 3.13            |
| Package management      | uv                     |
| Virtual environment     | uv-managed `.venv`     |
| Task automation         | just                   |
| Agent framework         | LangGraph              |
| LLM integration         | LangChain              |
| Database                | SQLite 3               |
| Dataset ingestion       | Pandas                 |
| Input validation        | Pydantic               |
| Similarity search       | Scikit-learn           |
| External search         | Web Search API         |
| Currency conversion     | Exchange-rate API      |
| Spreadsheet integration | Google Sheets MCP      |
| MCP client              | LangChain MCP Adapters |
| Authentication          | OAuth 2.0              |
| PDF generation          | LaTeX                  |
| PDF compilation         | PDFLaTeX / LuaLaTeX    |
| Configuration & secrets | `.env` + Python dotenv |

## 7.1 Development Environment

### Python and uv

- The project targets **Python 3.13**, pinned in `.python-version` and in `pyproject.toml` (`requires-python = ">=3.13,<3.14"`).
- **uv** manages the Python interpreter, dependencies, and the virtual environment. `pip` and `requirements.txt` are not used.
- Dependencies are declared in `pyproject.toml` and locked in `uv.lock`, which is committed for reproducible installs.
- The virtual environment lives in the project root at `.venv/` and is created and synchronized by `uv sync`. It is not committed.
- Commands run inside the environment with `uv run <command>`, so manual activation is optional.
- Development-only dependencies (pytest, ruff, etc.) go in a `dev` dependency group (`uv add --dev ...`).

Common commands:

```bash
uv python install 3.13      # install the interpreter if missing
uv sync                     # create .venv and install locked dependencies
uv add langgraph            # add a runtime dependency
uv add --dev pytest ruff    # add a development dependency
uv run python main.py       # run inside .venv
```

### Task automation with just

**just** replaces a Makefile as the project's command runner. All recipes live in a `justfile` at the project root and call tools through `uv run`. `set dotenv-load` makes just load `.env` automatically.

Proposed recipes:

| Recipe             | Purpose                                       |
| ------------------ | --------------------------------------------- |
| `just setup`       | Install Python 3.13 and sync `.venv` with uv  |
| `just download`    | Download the Kaggle dataset into `data/raw/`  |
| `just inspect`     | Profile the raw CSVs                          |
| `just db`          | Build `data/amazon_products.db` from the CSVs |
| `just validate-db` | Validate the imported data                    |
| `just run`         | Run the agent (`main.py`)                     |
| `just test`        | Run the test suite with pytest                |
| `just lint`        | Lint and check formatting with ruff           |
| `just fmt`         | Format the code with ruff                     |
| `just clean`       | Remove caches and generated reports           |

```just
set dotenv-load

default:
    @just --list

setup:
    uv python install 3.13
    uv sync

download *ARGS:
    uv run python scripts/download_dataset.py {{ARGS}}

db:
    uv run python scripts/create_database.py

run:
    uv run python main.py

test:
    uv run pytest
```

### Secrets with .env

- Secrets and environment-specific settings (LLM API keys, web search API key, exchange-rate API key, Google OAuth paths, spreadsheet ID) are stored in a `.env` file in the project root.
- `.env` is listed in `.gitignore` and is never committed.
- `.env.example` is committed with every variable name and empty or placeholder values, documenting the required configuration.
- The application loads `.env` with `python-dotenv`; just recipes also receive it through `set dotenv-load`.
- Google OAuth credential and token files are also kept out of version control.

Example `.env.example`:

```dotenv
LLM_MODEL=anthropic:claude-sonnet-5-5   # provider-native key: ANTHROPIC_API_KEY, OPENAI_API_KEY, ...
TAVILY_API_KEY=                          # web search
EXCHANGE_RATE_API_KEY=                   # optional
GOOGLE_OAUTH_CLIENT_SECRETS_PATH=.secrets/google_client_secret.json
GOOGLE_SHEETS_SPREADSHEET_ID=
KAGGLE_API_TOKEN=                        # just download
DATABASE_PATH=data/amazon_products.db
```

# 8. Proposed Project Structure

```text
amazon-product-intelligence-agent/
│
├── data/
│   ├── raw/
│   │   ├── amazon_products.csv
│   │   └── amazon_categories.csv
│   │
│   └── amazon_products.db
│
├── scripts/
│   ├── download_dataset.py
│   ├── inspect_dataset.py
│   ├── create_database.py
│   └── validate_database.py
│
├── src/product_intel/          # Python package (spec 01, decision D-01)
│   ├── config.py · db.py · models.py · errors.py · scoring.py · llm.py · cli.py
│   ├── ingestion/              # download, clean, load
│   ├── integrations/           # google_oauth.py, google_sheets_mcp.py
│   ├── tools/                  # the nine tools (one module each)
│   ├── reporting/              # LaTeX rendering and compiling
│   ├── graph/                  # state, nodes, routing, workflow
│   └── prompts/
│
├── reports/
│   ├── templates/
│   │   └── product_comparison.tex.j2
│   │
│   └── generated/
│
├── tests/
│
├── .venv/                 # uv-managed virtual environment (not committed)
├── .env                   # local secrets (not committed)
├── .env.example
├── .gitignore             # ignores .env, .venv/, .secrets/, data/
├── .python-version        # 3.13
├── pyproject.toml
├── uv.lock
├── justfile
├── main.py
└── README.md
```

# 9. Implementation Roadmap

## Phase 1: Dataset and Database

- ✅ Set up the environment: Python 3.13, uv, `.venv`, `justfile`, `.env` / `.env.example`, `.gitignore`.
- ✅ Download the two Kaggle CSV files automatically with `just download` (Kaggle CLI, `KAGGLE_API_TOKEN`).
- ✅ Inspect their columns (confirmed: no brand or description column).
- Define the final database schema.
- Implement CSV-to-SQLite ingestion.
- Create indexes.
- Validate the imported records.

**Deliverable:** A working SQLite database with two tables.

## Phase 2: Google Sheets MCP Integration

- Configure the Google Cloud project.
- Configure OAuth authentication.
- Connect to the Google Sheets MCP server.
- Create the `Amazon Product Comparisons` spreadsheet.
- Implement `get_product_comparison_pairs`.
- Retrieve and validate the two product IDs in each row.

**Deliverable:** A working Google Sheets integration.

## Phase 3: Core Tools

Implement:

- Product Search.
- Product Comparison.
- Currency Converter.
- Web Search.

Test every tool independently.

**Deliverable:** Four functional core tools.

## Phase 4: PDF Comparison Generator

- Create the LaTeX template.
- Design the two-column layout.
- Populate the template using Python.
- Add product images when available.
- Add comparison tables.
- Add the AI recommendation section.
- Compile and validate the generated PDF.

**Deliverable:** One professional PDF per product pair.

## Phase 5: Additional Intelligence Tools

Implement:

- Product Recommendation Engine.
- Similar Product Finder.
- Price Intelligence.
- Product Data Quality Checker.

**Deliverable:** Nine functional application tools, excluding the Google Sheets MCP integration.

## Phase 6: LangGraph Integration

- Define the graph state.
- Implement the agent node.
- Register custom and MCP tools.
- Implement ToolNode and conditional routing.
- Implement spreadsheet-row processing.
- Coordinate product retrieval and comparison.
- Generate one PDF per row.
- Add error handling and conversation persistence.

**Deliverable:** A working LangGraph agent.

## Phase 7: Testing and Demonstration

Test scenarios including:

1. Searching for products.
2. Comparing two products directly.
3. Converting product prices to COP.
4. Searching external product information.
5. Reading comparison pairs from Google Sheets.
6. Generating individual PDF reports for spreadsheet rows.
7. Handling missing product IDs and unavailable products.

**Deliverable:** A complete portfolio demonstration.

# 10. Optional Future Tools and Extensions

The following tools are not part of the initial MVP but could be implemented later.

| Tool                   | Description                                                                    |
| ---------------------- | ------------------------------------------------------------------------------ |
| Discount Finder        | Identify products with attractive discounts using current and original prices. |
| Brand Intelligence     | Analyze brands, product counts, average prices, and ratings.                   |
| Category Explorer      | Explore category hierarchies and product distributions.                        |
| Rating Analyzer        | Analyze product ratings and review-count distributions.                        |
| Product Ranking Engine | Rank products using configurable scoring criteria.                             |

Additional technical extensions:

- Vector Search for semantic product discovery.
- Embedding-based similarity search.
- Advanced recommendation algorithms.
- Historical price monitoring.
- Interactive product analytics dashboard.
- Excel and CSV export.
- Google Sheets write-back for comparison status and results.

These features will remain outside the initial MVP scope.

# 11. Scope and Assumptions

1. The Amazon catalog is stored locally in SQLite.
2. Each product belongs to exactly one category.
3. The database contains two tables: `products` and `categories`.
4. Google Sheets is the input source for product comparison pairs.
5. Each spreadsheet row contains exactly two product IDs.
6. Google Sheets access is handled through MCP.
7. The agent retrieves product information from SQLite.
8. Each row generates one independent comparison.
9. Each comparison generates one PDF report.
10. The PDF report compares exactly two products.
11. Currency conversion and web search require external services.
12. The LaTeX generator uses a local LaTeX compilation environment.
13. The Kaggle dataset is a catalog snapshot, not a transactional sales database.
14. We will not assume that historical prices, actual sales, or inventory quantities are available.
