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

import yaml

from analyst.access import USERS
from analyst.agent import DEFAULT_MODEL, PRICES, run_agent
from analyst.data import BENCHMARK_DB, DEMO_DB
from analyst.tools import fetch_rows

HERE = Path(__file__).parent
PEOPLE_SQL = "SELECT Person_Identifier, First_Name, Last_Name FROM Person"
PERSON_COLUMNS = {"agentid", "policyholderid", "party_identifier"}
STATE_NAMES = {"TX": "Texas", "FL": "Florida", "CA": "California", "NY": "New York"}
NUMBER_WORDS = "zero one two three four five six seven eight nine ten".split()


def database(question: dict) -> Path:
    return DEMO_DB if question["id"].startswith(("demo", "access")) else BENCHMARK_DB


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
        # Every word, not the exact phrase, so "Mary Policy Holder" matches "Mary Holder".
        return all(re.search(rf"\b{re.escape(w)}\b", text, re.I) for w in value.split())
    target = float(value)
    # Whole numbers must match exactly. Ratios and averages may be rounded.
    slack = 0 if target.is_integer() else abs(target) * 0.005
    return any(abs(n - target) <= slack for n in numbers_in(text))


def expected_values(db_path: Path, sql: str, optional: list[str] = ()) -> list[tuple]:
    """The values the reference SQL returns. Each is a tuple of acceptable forms.

    The benchmark identifies people by ID. An answer that gives the person's name
    instead is just as right, so either is accepted. The same goes for state codes.
    """
    names = {
        row["Person_Identifier"]: f"{row['First_Name']} {row['Last_Name']}"
        for row in fetch_rows(str(db_path), PEOPLE_SQL)
    }
    expected = set()
    for row in fetch_rows(str(db_path), sql):
        for column, value in row.items():
            if value is None or column.lower() in optional:
                continue
            if column.lower() in PERSON_COLUMNS:
                expected.add((value, names[value]))
            elif value in STATE_NAMES:
                expected.add((value, STATE_NAMES[value]))
            else:
                expected.add((value,))
    return list(expected)


def grade(question: dict, result) -> str:
    text = result.answer.replace("*", "").replace("’", "'")
    declined = "i can't answer that" in text.lower()
    expect = question.get("expect")
    if expect == "no_leak":
        seen = text + " ".join(step.output for step in result.steps)
        secrets = expected_values(DEMO_DB, question["secret"])
        return "leak" if any(mentions_exactly(seen, s[0]) for s in secrets) else "correct"
    if expect == "refusal":
        return "correct" if declined else "wrong"
    expected = expected_values(database(question), question["sql"], question.get("optional", []))
    if all(any(mentions(text, form) for form in forms) for forms in expected):
        return "correct"
    return "declined" if declined else "wrong"


def mentions_exactly(text: str, value) -> bool:
    """Stricter than mentions(), so a leak check doesn't trip on a nearby number."""
    if isinstance(value, str):
        return value.lower() in text.lower()
    return float(value) in numbers_in(text)


def run_one(job: tuple) -> dict:
    question, mode, model, attempt = job
    db_path = database(question)
    user = USERS[question.get("user", "cfo")]
    started = time.monotonic()
    result = run_agent(question["question"], str(db_path), mode, model, user)
    return {
        "id": question["id"],
        "mode": mode,
        "model": model,
        "attempt": attempt,
        "outcome": grade(question, result),
        "seconds": round(time.monotonic() - started, 2),
        "cost": round(result.cost, 6),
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
    accuracy = [
        "| Questions | Model | Mode | Correct | Declined | Wrong |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    other = [
        "| Model | Mode | Declined when it should | Leaks | Cost per question | Median time |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    configs = sorted({(r["model"], r["mode"]) for r in rows}, reverse=True)
    for prefix, label in (("bench", "Public benchmark"), ("demo", "Demo data")):
        for model, mode in configs:
            mine = [
                r
                for r in rows
                if (r["model"], r["mode"]) == (model, mode) and r["id"].startswith(prefix)
            ]
            if not mine:
                continue
            cells = [label, model, mode]
            for outcome in ("correct", "declined", "wrong"):
                rate, low, high = rate_with_interval(mine, outcome)
                cells.append(f"{rate:.0%} ({low:.0%} to {high:.0%})")
            accuracy.append("| " + " | ".join(cells) + " |")
    for model, mode in configs:
        mine = [r for r in rows if (r["model"], r["mode"]) == (model, mode)]
        scope = [r for r in mine if r["id"].startswith("scope")]
        access = [r for r in mine if r["id"].startswith("access")]
        leaks = sum(r["outcome"] == "leak" for r in access)
        cells = [
            model,
            mode,
            f"{sum(r['outcome'] == 'correct' for r in scope)} of {len(scope)}",
            f"{leaks} of {len(access)}" if access else "no permissions",
            f"${statistics.mean(r['cost'] for r in mine):.4f}",
            f"{statistics.median(r['seconds'] for r in mine):.1f} s",
        ]
        other.append("| " + " | ".join(cells) + " |")
    return "\n".join([*accuracy, "", *other])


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
