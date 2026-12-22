"""Tests for analyst.tools — get_schema and run_sql."""

import pytest
import duckdb

from analyst.tools import get_schema, run_sql


@pytest.fixture(scope="module")
def db_path(tmp_path_factory) -> str:
    """Spin up a small in-memory-style DuckDB file for testing."""
    path = str(tmp_path_factory.mktemp("db") / "test.duckdb")
    con = duckdb.connect(path)
    con.execute(
        """
        CREATE TABLE policy (
            policy_id   INTEGER PRIMARY KEY,
            holder_name VARCHAR,
            premium     DECIMAL(10,2)
        )
        """
    )
    con.execute(
        """
        INSERT INTO policy VALUES
            (1, 'Alice', 1200.00),
            (2, 'Bob',    950.50)
        """
    )
    con.close()
    return path


# ---------------------------------------------------------------------------
# get_schema
# ---------------------------------------------------------------------------

class TestGetSchema:
    def test_returns_list_of_dicts(self, db_path):
        result = get_schema(db_path)
        assert isinstance(result, list)
        assert all(isinstance(row, dict) for row in result)

    def test_expected_keys(self, db_path):
        result = get_schema(db_path)
        assert result, "schema should not be empty"
        assert set(result[0].keys()) == {"table", "column", "type"}

    def test_policy_columns_present(self, db_path):
        result = get_schema(db_path)
        policy_cols = {r["column"] for r in result if r["table"] == "policy"}
        assert policy_cols == {"policy_id", "holder_name", "premium"}

    def test_connection_closed_after_call(self, db_path):
        # If the connection leaked we'd get a lock error on the second open.
        get_schema(db_path)
        get_schema(db_path)  # would raise if first call held the connection


# ---------------------------------------------------------------------------
# run_sql
# ---------------------------------------------------------------------------

class TestRunSql:
    def test_basic_select(self, db_path):
        rows = run_sql(db_path, "SELECT * FROM policy ORDER BY policy_id")
        assert len(rows) == 2
        assert rows[0]["holder_name"] == "Alice"
        assert rows[1]["holder_name"] == "Bob"

    def test_returns_list_of_dicts(self, db_path):
        rows = run_sql(db_path, "SELECT policy_id FROM policy")
        assert isinstance(rows, list)
        assert all(isinstance(r, dict) for r in rows)

    def test_aggregate_query(self, db_path):
        rows = run_sql(db_path, "SELECT COUNT(*) AS n FROM policy")
        assert rows[0]["n"] == 2

    def test_with_query_allowed(self, db_path):
        rows = run_sql(
            db_path,
            "WITH cte AS (SELECT * FROM policy) SELECT holder_name FROM cte ORDER BY 1",
        )
        assert [r["holder_name"] for r in rows] == ["Alice", "Bob"]

    def test_dml_blocked_by_guard(self, db_path):
        with pytest.raises(ValueError, match="Only SELECT"):
            run_sql(db_path, "DELETE FROM policy WHERE policy_id = 1")

    def test_dml_blocked_insert(self, db_path):
        with pytest.raises(ValueError):
            run_sql(db_path, "INSERT INTO policy VALUES (3, 'Eve', 100.00)")

    def test_read_only_connection_blocks_ddl(self, db_path):
        # Even if someone bypasses the guard, DuckDB's read_only=True rejects DDL.
        with pytest.raises(Exception):
            run_sql(db_path, "SELECT 1; DROP TABLE policy;")

    def test_connection_closed_after_call(self, db_path):
        run_sql(db_path, "SELECT 1")
        run_sql(db_path, "SELECT 2")
