# governed-analyst

A natural language analytics agent that answers questions about insurance data by generating and executing SQL against a DuckDB database, powered by Claude and dbt.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

Set your Anthropic API key:

```bash
echo "ANTHROPIC_API_KEY=sk-ant-..." > .env
```

## Load data

Load the ACME Insurance sample data into DuckDB and build the metrics:

```bash
cd dbt
uv run dbt build --profiles-dir .
```

This creates `data/acme.duckdb`.

## Run the agent

```bash
uv run python src/analyst/agent.py "What is the loss ratio by policy?"
```

By default the agent only uses certified metrics. Add `--mode baseline` to let it write its own SQL instead.

## Run tests

```bash
uv run pytest
```

## Project structure

```
src/analyst/
  metrics.py    — certified metrics: list_metrics and query_metrics
  tools.py      — get_schema and run_sql (read-only DuckDB)
  agent.py      — Claude tool-use agent loop, governed or baseline mode
dbt/
  seeds/        — ACME Insurance CSV data
  models/       — clean tables and certified metric definitions
data/
  acme.duckdb   — local database (gitignored)
tests/
  pytest suite; needs no API key
```
