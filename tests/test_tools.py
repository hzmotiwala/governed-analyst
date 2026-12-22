"""Tests for analyst.tools — get_schema and run_sql."""

import datetime
import json
import pytest
import duckdb

from analyst.tools import get_schema, run_sql
from analyst.agent import _json_default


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
            premium     DECIMAL(10,2),
            start_date  DATE
        )
        """
    )
    con.execute(
        """
        INSERT INTO policy VALUES
            (1, 'Alice', 1200.00, '2022-01-01'),
            (2, 'Bob',    950.50, '2023-06-15')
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
        assert policy_cols == {"policy_id", "holder_name", "premium", "start_date"}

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


# ---------------------------------------------------------------------------
# _json_default serialization
# ---------------------------------------------------------------------------

class TestJsonDefault:
    def test_date_serializes_to_iso_string(self, db_path):
        rows = run_sql(db_path, "SELECT start_date FROM policy ORDER BY policy_id")
        result = json.dumps(rows, default=_json_default)
        assert "2022-01-01" in result
        assert "2023-06-15" in result

    def test_decimal_serializes_to_float(self, db_path):
        rows = run_sql(db_path, "SELECT premium FROM policy ORDER BY policy_id")
        result = json.dumps(rows, default=_json_default)
        data = json.loads(result)
        assert data[0]["premium"] == 1200.0
        assert data[1]["premium"] == 950.5

    def test_unknown_type_raises(self):
        with pytest.raises(TypeError):
            _json_default(object())


# ---------------------------------------------------------------------------
# run_sql can't reach files outside the database
# ---------------------------------------------------------------------------

class TestFileAccessBlocked:
    @pytest.mark.parametrize(
        "query",
        [
            "SELECT * FROM read_text('{path}')",
            "SELECT * FROM read_csv('{path}')",
            "SELECT * FROM '{path}'",
            "SELECT * FROM glob('{path}')",
        ],
    )
    def test_cannot_read_local_files(self, db_path, tmp_path, query):
        secret = tmp_path / "secret.csv"
        secret.write_text("key\nsk-secret\n")
        with pytest.raises(duckdb.PermissionException):
            run_sql(db_path, query.format(path=secret))

    def test_cannot_turn_file_access_back_on(self, db_path):
        with pytest.raises(duckdb.Error):
            run_sql(db_path, "SELECT 1; SET enable_external_access = true")
