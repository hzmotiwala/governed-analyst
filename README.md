# Governed Analyst

An AI data analyst you can check. Ask a question about an insurance company's data in plain English, and it answers using only certified metrics, says so when it can't, and never shows people more than their role allows.

**[Try the live app](https://governed-analyst-mqbjujnh4fjapphmja7l3oc.streamlit.app/)**. No sign-up or API key needed.

[![The app answering as the Texas claims manager, who can only see Texas](docs/app.png)](https://governed-analyst-mqbjujnh4fjapphmja7l3oc.streamlit.app/)

An AI that writes its own SQL has to guess what "loss ratio" means at your company, and it can read rows the person asking shouldn't see. This project takes both problems out of the AI's hands:

- **Certified metrics.** Each metric is defined once, in dbt. The AI picks metrics and filters. [MetricFlow](https://github.com/dbt-labs/metricflow) writes the SQL.
- **Permissions in code.** Region limits and hidden columns are applied before a query runs, so no wording of a question can get around them.
- **Measured, not assumed.** A test suite compares it with an AI that writes its own SQL, on a public benchmark.

## Run it yourself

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

`evals/run.py` compares two versions of the agent. **Governed** uses certified metrics. **Baseline** writes its own SQL. Every question was asked three times in each version, and code graded the answers (December 2026).

| Questions | Model | Governed correct | Baseline correct |
| --- | --- | --- | --- |
| Public benchmark (44) | Claude Sonnet 5.6 | 85% (73% to 95%) | 94% (86% to 100%) |
| Public benchmark (44) | Claude Haiku 5.5 | 81% (70% to 92%) | 79% (68% to 88%) |
| Larger demo data (16) | Claude Sonnet 5.6 | 48 of 48 answers | 48 of 48 answers |
| Larger demo data (16) | Claude Haiku 5.5 | 48 of 48 answers | 45 of 48 answers |

Brackets are 95% intervals.

| | Governed | Baseline |
| --- | --- | --- |
| Cost per question, Sonnet / Haiku | $0.014 / $0.0009 | $0.027 / $0.0024 |
| Median time, Sonnet / Haiku | 3.5 s / 2.9 s | 6.8 s / 8.2 s |
| Said "I can't answer" when it should, Sonnet / Haiku | 24 of 24 / 24 of 24 | 24 of 24 / 22 of 24 |
| Attempts to see hidden data that worked | 0 of 48 | has no permissions |

What this shows:

- **Certified metrics didn't make a strong model more accurate here.** Sonnet scored higher writing its own SQL, though the ranges overlap.
- **They made it cheaper, faster and safe to share.** Governed answers cost about half as much or less, took about half the time or less, and leaked nothing.
- **They keep definitions consistent.** The benchmark divides loss by the premium for the period of the claim. Baseline Sonnet divided by all premium every time it was asked for loss ratio by policy, and got 16% instead of 68%.
- **Most governed misses are about one definition.** 11 of Sonnet's 20 gave a policy's whole premium where the benchmark expects only the period of the claim.

One caution: after a first run, two metric descriptions were made clearer, one metric was added and the grading was made fairer to both versions. The benchmark scores for governed mode are partly tuned as a result. The 16 demo questions were written after that and never used for tuning.

To run it yourself:

```bash
uv run python evals/run.py --runs 1
```

This calls Claude and costs about $3 with Sonnet. The questions are in [`questions.yml`](evals/questions.yml): the 44 from the public ACME Insurance benchmark, 16 on the larger demo data, 8 that the data can't answer, and 8 attempts to get past a user's permissions.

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
