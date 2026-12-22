"""Runs the real page with a stand-in for the agent. No API calls."""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from analyst import agent, data
from analyst.agent import AgentResult, Step

APP = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")


@pytest.fixture
def app(monkeypatch):
    calls = []

    def fake_run(question, db_path, user):
        calls.append((question, user.title))
        output = json.dumps({"regions": "all", "rows": [{"premium": 5}], "sql": "SELECT 5"})
        return AgentResult(
            answer="Premium is $5.",
            model=agent.DEFAULT_MODEL,
            steps=[Step("query_metrics", {"metrics": ["premium"]}, output)],
            output_tokens=10,
        )

    monkeypatch.setattr(agent, "run_agent", fake_run)
    monkeypatch.setattr(data, "build_demo", lambda: None)
    page = AppTest.from_file(APP, default_timeout=30).run()
    page.calls = calls
    return page


def test_example_question_shows_an_answer(app):
    app.button[0].click().run()
    assert not app.exception
    assert any("Premium is \\$5." in m.value for m in app.markdown)
    assert app.calls == [("What is the loss ratio by state?", "CFO")]


def test_visit_limit(app):
    app.session_state["asked"] = 10
    app.button[0].click().run()
    assert app.calls == []
    assert "limit of 10 questions" in app.warning[0].value
