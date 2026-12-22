"""Builds the real databases once, so tests run on the same data as the app."""

import pytest

from analyst.data import build_benchmark, build_demo


# The files must be named acme: MetricFlow's SQL uses it as the database name.
@pytest.fixture(scope="session")
def acme_db(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("benchmark") / "acme.duckdb"
    build_benchmark(path)
    return str(path)


@pytest.fixture(scope="session")
def demo_db(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("demo") / "acme.duckdb"
    build_demo(path)
    return str(path)
