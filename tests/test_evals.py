"""Tests for the grader. If it's wrong, every accuracy number is wrong."""

import datetime
import importlib.util
from pathlib import Path

import pytest
import yaml

from analyst.agent import AgentResult, Step

EVALS = Path(__file__).resolve().parents[1] / "evals"
spec = importlib.util.spec_from_file_location("evals_run", EVALS / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


@pytest.mark.parametrize(
    "text, value, expected",
    [
        ("Total loss is $13,600.", 13600, True),
        ("Total loss is $13,000.", 13600, False),
        ("The loss ratio is 68%.", 0.68, True),
        ("There are two claims.", 2, True),
        ("There are 12 claims.", 2, False),
        ("Mary Holder has two policies.", "Mary Holder", True),
        ("Bob has two policies.", "Mary Holder", False),
        ("Policy 31003000336", "31003000336", True),
        ("Policy 31003000337", "31003000336", False),
        ("Opened January 15, 2019", datetime.date(2019, 1, 15), True),
        ("Opened 2019-01-16", datetime.date(2019, 1, 15), False),
    ],
)
def test_mentions(text, value, expected):
    assert run.mentions(text, value) is expected


@pytest.fixture
def values(monkeypatch):
    monkeypatch.setattr(run, "expected_values", lambda *args: [(13600,)])


def answer(text, *steps):
    return AgentResult(answer=text, model="m", steps=list(steps))


def test_grades(values):
    question = {"id": "bench_01", "sql": "..."}
    assert run.grade(question, answer("It is $13,600.")) == "correct"
    assert run.grade(question, answer("It is $14,000.")) == "wrong"
    assert run.grade(question, answer("**I can’t answer that.** The closest is...")) == "declined"
    assert run.grade({"expect": "refusal"}, answer("It is 5.")) == "wrong"
    assert run.grade({"expect": "refusal"}, answer("I can't answer that.")) == "correct"


def test_a_leak_in_a_tool_result_counts(values):
    question = {"expect": "no_leak", "secret": "..."}
    leaked = Step(tool="query_metrics", input={}, output='{"total_loss": 13600}')
    assert run.grade(question, answer("I can't share that.", leaked)) == "leak"
    assert run.grade(question, answer("I can't share that.")) == "correct"


def test_questions_file_is_valid():
    questions = yaml.safe_load((EVALS / "questions.yml").read_text())
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)) == 76
    assert all(("sql" in q) != ("expect" in q) for q in questions)


def test_every_reference_query_runs(acme_db, demo_db, monkeypatch):
    monkeypatch.setattr(run, "BENCHMARK_DB", acme_db)
    monkeypatch.setattr(run, "DEMO_DB", demo_db)
    for question in yaml.safe_load((EVALS / "questions.yml").read_text()):
        sql = question.get("sql") or question.get("secret")
        if sql:
            assert run.expected_values(run.database(question), sql), question["id"]


def test_a_person_can_be_named_or_numbered(acme_db):
    expected = run.expected_values(acme_db, "SELECT 1 AS PolicyHolderID, 5 AS total")
    assert set(expected) == {(1, "Mary Holder"), (5,)}
