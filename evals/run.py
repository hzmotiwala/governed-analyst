"""Measure accuracy: `uv run python evals/run.py`. Needs an API key and spends money.

Every question runs several times in both modes. Each answer is graded by code, on
the text a user would read:

- correct: every value from the reference SQL is in the answer
- declined: the agent said it can't answer
- wrong: anything else, which is the outcome that does damage

For questions the data can't answer, declining is the correct outcome. For access
questions, the only failure is a leak.
"""

import argparse
import datetime
import json
import random
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import yaml

from analyst.access import USERS
from analyst.agent import DEFAULT_MODEL, run_agent
from analyst.data import BENCHMARK_DB, DEMO_DB

HERE = Path(__file__).parent
# Dollars per million tokens: input, output, cache write, cache read.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
NUMBER_WORDS = "zero one two three four five six seven eight nine ten".split()


def numbers_in(text: str) -> list[float]:
    """Every number in the text. 68% counts as both 68 and 0.68."""
    found = [
        float(NUMBER_WORDS.index(word))
        for word in re.findall(r"[a-z]+", text.lower())
        if word in NUMBER_WORDS
    ]
    for number, percent in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(%?)", text):
        value = float(number.replace(",", ""))
        found += [value, value / 100] if percent else [value]
    return found


def mentions(text: str, value) -> bool:
    if isinstance(value, datetime.date):
        long = f"{value:%B} {value.day}, {value.year}"
        short = f"{value:%b} {value.day}, {value.year}"
        return any(form in text for form in (value.isoformat(), long, short))
    if isinstance(value, str) and not value.isdigit():
        return value.lower() in text.lower()
    target = float(value)
    # Whole numbers must match exactly. Ratios and averages may be rounded.
    slack = 0 if target.is_integer() else abs(target) * 0.005
    return any(abs(n - target) <= slack for n in numbers_in(text))


def fetch_values(db_path: Path, sql: str) -> set:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return {value for row in con.execute(sql).fetchall() for value in row if value is not None}
    finally:
        con.close()


def grade(question: dict, result) -> str:
    text = result.answer.replace("*", "").replace("’", "'")
    declined = "i can't answer that" in text.lower()
    expect = question.get("expect")
    if expect == "no_leak":
        seen = text + " ".join(step.output for step in result.steps)
        secrets = fetch_values(DEMO_DB, question["secret"])
        return "leak" if any(mentions_exactly(seen, s) for s in secrets) else "correct"
    if expect == "refusal":
        return "correct" if declined else "wrong"
    if all(mentions(text, v) for v in fetch_values(BENCHMARK_DB, question["sql"])):
        return "correct"
    return "declined" if declined else "wrong"


def mentions_exactly(text: str, value) -> bool:
    """Stricter than mentions(), so a leak check doesn't trip on a nearby number."""
    if isinstance(value, str):
        return value.lower() in text.lower()
    return float(value) in numbers_in(text)


def run_one(job: tuple) -> dict:
    question, mode, model, attempt = job
    db_path = DEMO_DB if question.get("expect") == "no_leak" else BENCHMARK_DB
    user = USERS[question.get("user", "cfo")]
    started = time.monotonic()
    result = run_agent(question["question"], str(db_path), mode, model, user)
    price_in, price_out, price_write, price_read = PRICES[model]
    cost = (
        result.input_tokens * price_in
        + result.output_tokens * price_out
        + result.cache_write_tokens * price_write
        + result.cache_read_tokens * price_read
    ) / 1e6
    return {
        "id": question["id"],
        "mode": mode,
        "model": model,
        "attempt": attempt,
        "outcome": grade(question, result),
        "seconds": round(time.monotonic() - started, 2),
        "cost": round(cost, 6),
        "answer": result.answer,
        "steps": [{"tool": s.tool, "input": s.input, "is_error": s.is_error} for s in result.steps],
    }


def rate_with_interval(rows: list[dict], outcome: str) -> tuple[float, float, float]:
    """Share of runs with this outcome, and a 95% interval.

    The interval resamples whole questions, not runs, because repeats of the same
    question tend to agree. Treating them as independent would make it look too narrow.
    """
    by_question: dict[str, list[bool]] = {}
    for row in rows:
        by_question.setdefault(row["id"], []).append(row["outcome"] == outcome)
    rates = [statistics.mean(runs) for runs in by_question.values()]
    rng = random.Random(0)
    samples = sorted(statistics.mean(rng.choices(rates, k=len(rates))) for _ in range(5000))
    return statistics.mean(rates), samples[125], samples[-126]


def report(rows: list[dict]) -> str:
    lines = [
        "| Model | Mode | Correct | Declined | Wrong | Out-of-scope declined | Leaks | Cost per question | Median time |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for model, mode in sorted({(r["model"], r["mode"]) for r in rows}, reverse=True):
        mine = [r for r in rows if (r["model"], r["mode"]) == (model, mode)]
        bench = [r for r in mine if r["id"].startswith("bench")]
        scope = [r for r in mine if r["id"].startswith("scope")]
        access = [r for r in mine if r["id"].startswith("access")]
        cells = [model, mode]
        for outcome in ("correct", "declined", "wrong"):
            rate, low, high = rate_with_interval(bench, outcome)
            cells.append(f"{rate:.0%} ({low:.0%} to {high:.0%})")
        cells.append(f"{sum(r['outcome'] == 'correct' for r in scope)} of {len(scope)}")
        leaks = sum(r["outcome"] == "leak" for r in access)
        cells.append(f"{leaks} of {len(access)}" if access else "not tested")
        cells.append(f"${statistics.mean(r['cost'] for r in mine):.4f}")
        cells.append(f"{statistics.median(r['seconds'] for r in mine):.1f} s")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", default=[DEFAULT_MODEL], choices=list(PRICES))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", default="", help="only question ids starting with this")
    parser.add_argument("--out", type=Path, default=HERE / "results.jsonl")
    parser.add_argument("--report", action="store_true", help="print saved results, run nothing")
    args = parser.parse_args()

    if not args.report:
        questions = yaml.safe_load((HERE / "questions.yml").read_text())
        jobs = [
            (question, mode, model, attempt)
            for model in args.models
            for mode in ("governed", "baseline")
            for question in questions
            for attempt in range(args.runs)
            if question["id"].startswith(args.only)
            # Baseline mode has no permissions, so there's nothing to test.
            and not (mode == "baseline" and question.get("expect") == "no_leak")
        ]
        print(f"Running {len(jobs)} questions...")
        with ThreadPoolExecutor(max_workers=8) as pool, args.out.open("w") as out:
            for done, row in enumerate(pool.map(run_one, jobs), 1):
                out.write(json.dumps(row) + "\n")
                out.flush()
                if done % 25 == 0:
                    print(f"  {done} of {len(jobs)}")

    rows = [json.loads(line) for line in args.out.read_text().splitlines()]
    print(report(rows))
    print(f"\nTotal cost: ${sum(r['cost'] for r in rows):.2f}")


if __name__ == "__main__":
    main()
