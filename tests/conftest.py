"""Builds the real dbt project once, so metric tests run on the sample data."""

import os
import subprocess
from pathlib import Path

import pytest

DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"


@pytest.fixture(scope="session")
def acme_db(tmp_path_factory) -> str:
    # The file must be named acme: MetricFlow's SQL uses it as the database name.
    path = tmp_path_factory.mktemp("acme") / "acme.duckdb"
    subprocess.run(
        ["dbt", "build", "--quiet", "--profiles-dir", "."],
        cwd=DBT_DIR,
        env={**os.environ, "DBT_DUCKDB_PATH": str(path)},
        check=True,
    )
    return str(path)
