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

Build the databases:

```bash
uv run python -m analyst.data
```

This creates `data/acme.duckdb` (the ACME Insurance benchmark, unchanged) and `data/demo/acme.duckdb` (the same tables plus generated policies in four states).

## Run the agent

```bash
uv run python src/analyst/agent.py "What is the loss ratio by policy?"
```

By default the agent only uses certified metrics. Add `--mode baseline` to let it write its own SQL instead.

Add `--user texas_manager` or `--user analyst` to ask as someone with less access.

## Run the web app

```bash
uv run streamlit run streamlit_app.py
```

## Run tests

```bash
uv run pytest
```

## Measure accuracy

```bash
uv run python evals/run.py --runs 1
```

This asks 60 questions in both modes and prints accuracy, cost and speed. It calls Claude, so it needs an API key and costs money.

## Project structure

```
src/analyst/
  access.py     — who can see what
  data.py       — builds the databases
  metrics.py    — certified metrics: list_metrics and query_metrics
  tools.py      — get_schema and run_sql (read-only DuckDB)
  agent.py      — Claude tool-use agent loop, governed or baseline mode
dbt/
  seeds/        — ACME Insurance CSV data
  models/       — clean tables and certified metric definitions
data/
  acme.duckdb   — local database (gitignored)
evals/
  questions.yml — 60 questions with known answers
  run.py        — asks them, grades the answers and prints a report
tests/
  pytest suite; needs no API key
```
