import duckdb


def _connect(db_path: str) -> duckdb.DuckDBPyConnection:
    """Open the database read-only and sealed off from the rest of the machine.

    Without enable_external_access=False, a SELECT can read any local file
    (for example read_text('.env')). lock_configuration stops SQL from
    turning that access back on.
    """
    return duckdb.connect(
        db_path,
        read_only=True,
        config={"enable_external_access": False, "lock_configuration": True},
    )


def get_schema(db_path: str) -> list[dict]:
    """Return every table and column from the DuckDB file.

    Returns a list of dicts with keys: table, column, type.
    """
    con = _connect(db_path)
    try:
        rows = con.execute(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'main'
            ORDER BY table_name, ordinal_position
            """
        ).fetchall()
        return [{"table": t, "column": c, "type": dt} for t, c, dt in rows]
    finally:
        con.close()


def run_sql(db_path: str, sql: str) -> list[dict]:
    """Execute a read-only SQL query and return rows as a list of dicts.

    Raises ValueError for any statement that is not a SELECT or WITH.
    DuckDB's read_only=True also enforces this at the driver level.
    """
    stripped = sql.strip().upper()
    if not stripped.startswith("SELECT") and not stripped.startswith("WITH"):
        raise ValueError(f"Only SELECT/WITH queries are allowed. Got: {sql[:80]!r}")

    return fetch_rows(db_path, sql)


def fetch_rows(db_path: str, sql: str) -> list[dict]:
    """Run SQL on a sealed connection and return rows as a list of dicts."""
    con = _connect(db_path)
    try:
        rel = con.execute(sql)
        cols = [desc[0] for desc in rel.description]
        return [dict(zip(cols, row)) for row in rel.fetchall()]
    finally:
        con.close()
