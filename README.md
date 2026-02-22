# Text-to-SQL Multi-Agent System

A local, privacy-first text-to-SQL engine that converts natural language questions
into executable PostgreSQL queries. Built with LangGraph, Ollama, and
sentence-transformers -- no cloud APIs required.

Designed for the Bloom university admissions database (186 tables across 4 schemas).


## Architecture

```
User Question
     |
     v
[Planner] ---- Analyzes question, picks tables, identifies filter terms
     |
     v
[Schema Validator] ---- Validates planner output against real DB schema
     |
     v
[Entity Resolver] ---- Semantic search to match user terms to actual DB values
     |
     v
[SQL Generator] ---- Writes SQL using plan + resolved values + schema
     |
     v
[Validator] ---- Executes SQL in rolled-back transaction, enriches errors
     |
     +---> Success: return results
     +---> Error: retry Generator (up to 3 times) with enriched error feedback
```

Each node runs as a LangGraph state machine node. State is passed between nodes
as a typed dictionary.


## Key Features

- Multi-agent pipeline with specialized LLM roles (planning vs SQL writing)
- Semantic value resolution -- matches fuzzy user terms ("police") to exact
  database values ("Defence", "Government Service") using embedding similarity
- Schema validation that catches hallucinated columns before SQL generation
- Inferred join path discovery via BFS graph traversal (handles sparse FK graphs)
- Smart error enrichment on SQL failures (type mismatches, missing columns)
- Query caching -- successful queries become few-shot examples for future runs
- GPU auto-detection for embedding model (CUDA, MPS, or CPU fallback)
- Read-only execution with transaction rollback for safety


## Requirements

- Python 3.11+
- PostgreSQL database (target database)
- Ollama running locally with the required models

### Python Dependencies

```
langchain-ollama
langgraph
psycopg2-binary
sentence-transformers
numpy
tabulate
```

### Ollama Models

Pull the required models before first run:

```bash
ollama pull gpt-oss:latest         # Planner (reasoning/planning)
ollama pull qwen2.5-coder:32b      # SQL Generator (code generation)
```

For machines with less RAM, use a smaller SQL model:

```bash
ollama pull qwen2.5-coder:14b      # Lighter alternative (~9 GB)
```

Set the model via environment variable if different from defaults:

```bash
export T2SQL_SQL_MODEL=qwen2.5-coder:14b
```


## Setup

1. Clone the repository:

```bash
git clone <repo-url>
cd Proj_Extract
```

2. Install dependencies (using conda or pip):

```bash
pip install langchain-ollama langgraph psycopg2-binary sentence-transformers numpy tabulate
```

3. Configure database connection. Either edit `text2sql/config.py` directly or
   set environment variables:

```bash
export T2SQL_DB_HOST=your-db-host
export T2SQL_DB_PORT=5432
export T2SQL_DB_NAME=your-db-name
export T2SQL_DB_USER=your-db-user
export T2SQL_DB_PASSWORD=your-db-password
```

4. Make sure Ollama is running:

```bash
ollama serve
```


## Usage

Run the interactive CLI:

```bash
python -m text2sql.cli
```

Example session:

```
> Your question: fetch me all the student names

[Planner] Analyzing question...
[SchemaValidator] Validated: 3 tables, 2 select columns, 1 filters.
[Resolver] Searching for 'student' in host.roles.name...
    -> Student (score: 1.0000) [host.roles.name]
[Generator] Writing SQL...

[RESULT] 42 row(s):
| first_name | last_name |
|------------|-----------|
| John       | Doe       |
| Jane       | Smith     |
...
```

Commands:
- Type your question in plain English
- `refresh` -- rebuild schema and value caches from the database
- `quit` or `exit` -- exit the CLI


## Configuration

All configuration is in `text2sql/config.py`:

| Setting | Default | Description |
|---------|---------|-------------|
| `PLANNER_MODEL` | `gpt-oss:latest` | Ollama model for query planning |
| `SQL_MODEL` | `qwen2.5-coder:32b` | Ollama model for SQL generation |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Sentence-transformers model for value matching |
| `MAX_RETRIES` | `3` | Max SQL generation retries on error |
| `SEMANTIC_TOP_K` | `5` | Top-K results from semantic value search |
| `LLM_TIMEOUT` | `180` | Seconds to wait for Ollama response |
| `TARGET_SCHEMAS` | `applicant, host, quota, staff` | Database schemas to index |

All settings can be overridden via `T2SQL_*` environment variables.


## Project Structure

```
text2sql/
  __init__.py
  cli.py              -- Interactive CLI entry point
  config.py            -- All configuration and constants
  db.py                -- Read-only database connection manager
  graph.py             -- LangGraph state machine definition
  prompts.py           -- LLM prompt templates
  query_cache.py       -- Caches successful queries for few-shot learning
  schema_loader.py     -- Schema extraction, caching, and join graph BFS
  semantic_layer.py    -- Embedding-based value resolution
  nodes/
    __init__.py
    planner.py         -- Analyzes question, selects tables
    schema_validator.py-- Validates planner output against real schema
    resolver.py        -- Resolves user terms to DB values via embeddings
    generator.py       -- Generates SQL from plan + resolved values
    validator.py       -- Executes SQL, enriches errors for retries
  .cache/              -- Auto-generated cache directory (gitignored)
```


## How It Works

1. The **Planner** receives the full database schema (table names, columns, FKs)
   and identifies which tables, columns, and filter terms are relevant.

2. The **Schema Validator** checks the planner output against the real schema,
   removing any hallucinated columns and fixing near-matches.

3. The **Entity Resolver** takes filter terms (e.g., "student") and uses
   sentence-transformers embeddings to find the closest matching values in the
   database. It also enriches the table list with any tables discovered during
   semantic search.

4. The **SQL Generator** receives the validated plan, resolved values, and
   detailed schema (including inferred join paths). It writes executable SQL.
   Previously successful queries are injected as few-shot examples.

5. The **Validator** executes the SQL in a rolled-back transaction. On failure,
   it parses the error (type mismatches, missing columns) and sends enriched
   feedback back to the generator for retry.


## GPU Support

The embedding model (sentence-transformers) auto-detects available hardware:
- CUDA GPU: used automatically if PyTorch detects CUDA
- Apple Silicon (MPS): used automatically on macOS with M-series chips
- CPU: fallback if no GPU is available

Ollama handles its own GPU detection independently.
