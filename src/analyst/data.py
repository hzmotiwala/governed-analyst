"""Build the databases: `uv run python -m analyst.data`.

- data/acme.duckdb is the public ACME Insurance benchmark, unchanged. It has two
  policies and two claims, so the accuracy tests use it but it's too small to explore.
- data/demo/acme.duckdb is the same tables plus generated policies in four states.
  The rows are made up, and the same every time. The web app uses it.

Both files are named acme because MetricFlow's SQL uses that as the database name.
"""

import datetime
import os
import random
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DBT_DIR = ROOT / "dbt"
BENCHMARK_DB = ROOT / "data" / "acme.duckdb"
DEMO_DB = ROOT / "data" / "demo" / "acme.duckdb"

STATES = {"TX": 1.0, "FL": 1.5, "CA": 1.2, "NY": 0.8}  # state: relative loss size
FIRST_NAMES = """Ana Ben Chloe David Elena Farid Grace Hugo Iris Jamal Kira Leo Maya Noah Olga Pablo
Quinn Rosa Sam Tara Uma Victor Wendy Yusuf Zoe""".split()
LAST_NAMES = """Abbott Barnes Castro Dunn Ellis Flores Grant Hayes Iyer Jones Klein Lopez Mercer Nolan
Ortiz Patel Quigley Reyes Shaw Tran Usman Vance Walsh Young Zhang""".split()
AGENTS = range(1001, 1009)
FIRST_ID = 2001  # well above the benchmark's own ids


def _dbt(db_path: Path, *args: str) -> None:
    # A separate process, because dbt would otherwise keep the database file open.
    command = [sys.executable, "-m", "dbt.cli.main", *args, "--quiet", "--profiles-dir", "."]
    env = {
        **os.environ,
        "DBT_DUCKDB_PATH": str(db_path.resolve()),
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    subprocess.run(command, cwd=DBT_DIR, env=env, check=True)


def _demo_rows(policies: int = 400) -> dict[str, list[dict]]:
    """Make up policies, coverage years and claims, as rows for each raw table."""
    rng = random.Random(7)
    rows: dict[str, list[dict]] = {}

    def add(table: str, **values) -> None:
        rows.setdefault(table, []).append(values)

    names = [(first, last) for first in FIRST_NAMES for last in LAST_NAMES]
    rng.shuffle(names)

    def add_person(person_id: int) -> None:
        first, last = names.pop()  # each name is used once
        add("Party", Party_Identifier=person_id)
        add("Person", Person_Identifier=person_id, First_Name=first, Last_Name=last)

    for agent_id in AGENTS:
        add_person(agent_id)

    coverage_id = amount_id = claim_id = claim_amount_id = FIRST_ID
    for policy_id in range(FIRST_ID, FIRST_ID + policies):
        state = rng.choices(list(STATES), weights=[4, 3, 3, 2])[0]
        start = datetime.date(rng.randint(2021, 2023), rng.randint(1, 12), 1)
        years = rng.randint(1, 3)

        add_person(policy_id)
        add("Agreement_Party_Role", Agreement_Identifier=policy_id, Party_Identifier=policy_id, Party_Role_Code="PH")
        add("Agreement_Party_Role", Agreement_Identifier=policy_id, Party_Identifier=rng.choice(AGENTS), Party_Role_Code="AG")
        add("Geographic_Location", Geographic_Location_Identifier=policy_id, State_Code=state)
        add("Insurable_Object", Insurable_Object_Identifier=policy_id, Geographic_Location_Identifier=policy_id)
        add(
            "Policy",
            Policy_Identifier=policy_id,
            Policy_Number=str(31003000000 + policy_id),
            Effective_Date=start,
            Expiration_Date=start.replace(year=start.year + years) - datetime.timedelta(days=1),
        )

        premium = rng.randrange(8000, 24000, 500)
        for year in range(years):
            year_start = start.replace(year=start.year + year)
            year_end = start.replace(year=start.year + year + 1) - datetime.timedelta(days=1)
            add(
                "Policy_Coverage_Detail",
                Policy_Coverage_Detail_Identifier=coverage_id,
                Policy_Identifier=policy_id,
                Insurable_Object_Identifier=policy_id,
                Effective_Date=year_start,
                Expiration_Date=year_end,
            )
            for is_premium, value in ((False, 1_000_000), (True, premium + 500 * year)):
                add(
                    "Policy_Amount",
                    Policy_Amount_Identifier=amount_id,
                    Policy_Identifier=policy_id,
                    Policy_Coverage_Detail_Identifier=coverage_id,
                    Effective_Date=year_start,
                    Policy_Amount=value,
                )
                if is_premium:
                    add("Premium", Policy_Amount_Identifier=amount_id)
                amount_id += 1

            if rng.random() < 0.35:
                opened = year_start + datetime.timedelta(days=rng.randint(5, 330))
                is_open = rng.random() < 0.1
                add(
                    "Claim",
                    Claim_Identifier=claim_id,
                    Company_Claim_Number=12310000 + claim_id,
                    Catastrophe_Identifier=rng.randint(1, 4),
                    Insurable_Object_Identifier=policy_id,
                    Claim_Open_Date=opened,
                    Claim_Close_Date=None if is_open else opened + datetime.timedelta(days=rng.randint(7, 90)),
                )
                add("Claim_Coverage", Claim_Identifier=claim_id, Policy_Coverage_Detail_Identifier=coverage_id)
                size = premium * STATES[state] * rng.uniform(0.1, 1.1)
                for table, share in (
                    ("Loss_Payment", 0.0 if is_open else 0.6),
                    ("Loss_Reserve", 0.7 if is_open else 0.1),
                    ("Expense_Payment", 0.2),
                    ("Expense_Reserve", 0.1),
                ):
                    add(
                        "Claim_Amount",
                        Claim_Amount_Identifier=claim_amount_id,
                        Claim_Identifier=claim_id,
                        Claim_Amount=round(size * share),
                    )
                    add(table, Claim_Amount_Identifier=claim_amount_id)
                    claim_amount_id += 1
                claim_id += 1
            coverage_id += 1
    return rows


def build_benchmark(path: Path = BENCHMARK_DB) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _dbt(path, "build")


def build_demo(path: Path = DEMO_DB) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _dbt(path, "seed", "--full-refresh")
    con = duckdb.connect(str(path))
    try:
        con.execute("BEGIN")
        for table, rows in _demo_rows().items():
            columns = list(rows[0])
            con.executemany(
                f'INSERT INTO "{table}" ({", ".join(columns)}) VALUES ({", ".join("?" for _ in columns)})',
                [[row[c] for c in columns] for row in rows],
            )
        con.execute("COMMIT")
    finally:
        con.close()
    _dbt(path, "run")
    _dbt(path, "test")


if __name__ == "__main__":
    build_benchmark()
    build_demo()
    print(f"Built {BENCHMARK_DB} and {DEMO_DB}")
