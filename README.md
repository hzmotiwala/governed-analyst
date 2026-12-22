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

Seed the ACME Insurance sample data into DuckDB:

```bash
cd dbt
uv run dbt seed --profiles-dir .
```

This creates `data/acme.duckdb`.

## Run the agent

```bash
export $(cat .env | xargs)
uv run python src/analyst/agent.py "how many fire claims are there?"
```

## Run tests

```bash
uv run pytest
```

## Project structure

```
src/analyst/
  tools.py      — get_schema and run_sql (read-only DuckDB)
  agent.py      — Claude tool-use agent loop
dbt/
  seeds/        — ACME Insurance CSV data
  models/       — dbt transformation models
data/
  acme.duckdb   — local database (gitignored)
tests/
  test_tools.py — pytest suite for tools
```
