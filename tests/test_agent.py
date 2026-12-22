"""Tests for analyst.agent — tool results and the agent loop. No API calls."""

import json
from types import SimpleNamespace

import duckdb
import pytest

from analyst import agent
from analyst.access import USERS


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "test.duckdb")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE claim (id INTEGER, opened DATE, amount DECIMAL(10,2))")
    con.execute("INSERT INTO claim VALUES (1, '2019-01-15', 1200.50)")
    con.close()
    return path


USAGE = SimpleNamespace(
    input_tokens=10,
    output_tokens=5,
    cache_read_input_tokens=0,
    cache_creation_input_tokens=0,
)


def reply(stop_reason: str, *content):
    return SimpleNamespace(stop_reason=stop_reason, content=list(content), usage=USAGE)


def fake_claude(monkeypatch, responses: list) -> list:
    """Replace the API with canned responses. Returns the messages sent each turn."""
    seen = []

    def create(**kwargs):
        seen.append(list(kwargs["messages"]))
        return responses[min(len(seen), len(responses)) - 1]

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(agent.anthropic, "Anthropic", lambda: client)
    return seen


def tool_use(sql: str, id: str = "t1"):
    return SimpleNamespace(type="tool_use", id=id, name="run_sql", input={"sql": sql})


def test_dates_and_decimals_serialize(db_path):
    result = agent.call_tool(tool_use("SELECT opened, amount FROM claim"), db_path, USERS["cfo"])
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
    result = agent.call_tool(tool_use(sql), db_path, USERS["cfo"])
    assert result["is_error"] is True
    assert result["tool_use_id"] == "t1"
    assert result["content"]


def test_agent_retries_after_bad_sql(db_path, monkeypatch):
    """Claude sends bad SQL, sees the error, then sends good SQL."""
    seen = fake_claude(
        monkeypatch,
        [
            reply("tool_use", tool_use("SELECT nope FROM claim")),
            reply("tool_use", tool_use("SELECT id FROM claim", "t2")),
            reply("end_turn", SimpleNamespace(type="text", text="One claim.")),
        ],
    )
    result = agent.run_agent("how many claims?", db_path, mode="baseline")

    assert result.answer == "One claim."
    assert [step.is_error for step in result.steps] == [True, False]
    assert result.input_tokens == 30
    assert seen[1][-1]["content"][0]["is_error"] is True
    assert json.loads(seen[2][-1]["content"][0]["content"]) == [{"id": 1}]


def test_agent_stops_when_claude_never_finishes(db_path, monkeypatch):
    seen = fake_claude(monkeypatch, [reply("tool_use", tool_use("SELECT 1"))])
    result = agent.run_agent("loop", db_path, mode="baseline")
    assert len(seen) == agent.MAX_TURNS
    assert "stopped" in result.answer


def test_governed_mode_has_no_sql_tool():
    _, tools = agent.MODES["governed"]
    assert {tool["name"] for tool in tools} == {"list_metrics", "query_metrics"}
