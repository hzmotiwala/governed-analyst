"""Tests for analyst.agent — tool results and the agent loop. No API calls."""

import json
from types import SimpleNamespace

import duckdb
import pytest

from analyst import agent


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "test.duckdb")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE claim (id INTEGER, opened DATE, amount DECIMAL(10,2))")
    con.execute("INSERT INTO claim VALUES (1, '2019-01-15', 1200.50)")
    con.close()
    return path


def tool_use(sql: str, id: str = "t1"):
    return SimpleNamespace(type="tool_use", id=id, name="run_sql", input={"sql": sql})


def test_dates_and_decimals_serialize(db_path):
    result = agent.call_tool(tool_use("SELECT opened, amount FROM claim"), db_path)
    assert "is_error" not in result
    assert json.loads(result["content"]) == [{"opened": "2019-01-15", "amount": 1200.5}]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT nope FROM claim",  # unknown column
        "SELEC 1",  # rejected by the SELECT/WITH guard
        "SELECT INTERVAL 1 DAY AS x",  # type that JSON can't hold
    ],
)
def test_bad_sql_becomes_error_result(db_path, sql):
    result = agent.call_tool(tool_use(sql), db_path)
    assert result["is_error"] is True
    assert result["tool_use_id"] == "t1"
    assert result["content"]


def test_agent_retries_after_bad_sql(db_path, monkeypatch):
    """Claude sends bad SQL, sees the error, then sends good SQL."""
    responses = [
        SimpleNamespace(stop_reason="tool_use", content=[tool_use("SELECT nope FROM claim")]),
        SimpleNamespace(stop_reason="tool_use", content=[tool_use("SELECT id FROM claim", "t2")]),
        SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="One claim.")],
        ),
    ]
    seen = []

    def create(**kwargs):
        seen.append(list(kwargs["messages"]))
        return responses[len(seen) - 1]

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(agent.anthropic, "Anthropic", lambda: client)

    assert agent.run_agent("how many claims?", db_path) == "One claim."
    assert seen[1][-1]["content"][0]["is_error"] is True
    assert json.loads(seen[2][-1]["content"][0]["content"]) == [{"id": 1}]
