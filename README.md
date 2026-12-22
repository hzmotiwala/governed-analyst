# Governed Analyst

An AI data analyst you can check. Ask a question about an insurance company's data in plain English, and it answers using only certified metrics, says so when it can't, and never shows people more than their role allows.

Most AI analysts write their own SQL. That gives confident answers that can be wrong, because the AI has to guess what "loss ratio" means, and it can read rows the person asking shouldn't see. This project takes the guessing away:

- **Certified metrics.** Each metric is defined once, in dbt. The AI picks metrics and filters. [MetricFlow](https://github.com/dbt-labs/metricflow) writes the SQL.
- **Permissions in code.** Region limits and hidden columns are applied before a query runs, so no wording of a question can get around them.
- **Measured, not assumed.** A test suite compares it with an AI that writes its own SQL, on a public benchmark.

## Try it

You need [uv](https://docs.astral.sh/uv/) and an [Anthropic API key](https://platform.claude.com/settings/keys).

```bash
git clone https://github.com/hzmotiwala/governed-analyst
cd governed-analyst
uv sync
echo "ANTHROPIC_API_KEY=your-key" > .env
uv run python -m analyst.data                # builds the sample databases
uv run streamlit run streamlit_app.py        # opens the web app
```

Or ask from the command line:

```bash
export DB_PATH=data/demo/acme.duckdb
uv run python src/analyst/agent.py "What is the loss ratio by state?"
uv run python src/analyst/agent.py "What is the total loss in Florida?" --user texas_manager
```

## How it works

```mermaid
flowchart LR
    Q[Question] --> A[Claude]
    A -- "metrics, filters" --> P[Permission check]
    P --> M[MetricFlow writes SQL]
    M --> D[(DuckDB, read-only)]
    D -- rows --> A
    A --> R[Answer]
```

1. Claude reads the list of metrics this user can see, then asks for the ones it needs.
2. The permission check refuses hidden columns and adds the user's region filter.
3. MetricFlow turns the request into SQL from the metric definitions.
4. The SQL runs on a read-only connection that can't open any other file.
5. Claude answers from the rows. The web app shows the metrics, rows and SQL behind each answer.

There are three sample users. They live in [`access.py`](src/analyst/access.py):

| User | Can see |
| --- | --- |
| CFO | Every region, and who the policy holders are |
| Texas claims manager | Texas only |
| Analyst | Every region, but not who the policy holders are |

## Accuracy

`evals/run.py` asks 76 questions and grades the answers in code: the 44 questions of the public ACME Insurance benchmark, 16 more on the larger demo data, 8 that the data can't answer, and 8 attempts to get past a user's permissions. It asks them twice, once with certified metrics and once with an AI that writes its own SQL.

```bash
uv run python evals/run.py --runs 1
```

This calls Claude, so it costs money. Add `--models` to compare models.

## Use your own data

1. Put your tables in `dbt/seeds`, or point `dbt/profiles.yml` at your database.
2. Define your metrics in [`dbt/models/marts`](dbt/models/marts).
3. Set who can see what in [`access.py`](src/analyst/access.py).

The region filter expects a `policy__region` dimension, so change that name in [`metrics.py`](src/analyst/metrics.py) if yours is different. Only DuckDB is supported today.

## Limits

- Users are picked from a list. There is no sign-in, so add one before using real data.
- It answers questions about metrics, not requests for lists of records.
- The benchmark data is tiny: two policies and two claims. The web app adds 400 made-up policies so there is something to explore.

## Project layout

```
streamlit_app.py    the web app
src/analyst/
  agent.py          the loop between Claude and its tools
  metrics.py        certified metrics, with permissions applied
  access.py         who can see what
  tools.py          the read-only database connection
  limits.py         daily spending limits for the web app
  data.py           builds the sample databases
dbt/                sample data, tables and metric definitions
evals/              accuracy questions and the script that grades them
tests/              run with `uv run pytest`, no API key needed
```

## License

[Apache 2.0](LICENSE). The sample data comes from data.world's [Chat with your Data benchmark](https://github.com/datadotworld/cwd-benchmark-data), also Apache 2.0.
