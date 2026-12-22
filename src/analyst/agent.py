import datetime
import decimal
import json
import os
import sys

import anthropic
import duckdb
from dotenv import load_dotenv

load_dotenv()

from analyst.tools import get_schema, run_sql


TOOLS = [
    {
        "name": "get_schema",
        "description": (
            "Return every table and column in the database with its data type. "
            "Call this first to understand what data is available before writing SQL."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "run_sql",
        "description": (
            "Execute a read-only SELECT query against the database and return the rows. "
            "Only SELECT and WITH queries are permitted."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "A valid DuckDB SELECT or WITH query.",
                }
            },
            "required": ["sql"],
        },
    },
]


def _json_default(obj):
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return obj.isoformat()
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def dispatch(tool_name: str, tool_input: dict, db_path: str) -> str:
    if tool_name == "get_schema":
        return json.dumps(get_schema(db_path), default=_json_default)
    if tool_name == "run_sql":
        return json.dumps(run_sql(db_path, tool_input["sql"]), default=_json_default)
    raise ValueError(f"Unknown tool: {tool_name}")


def call_tool(block, db_path: str) -> dict:
    """Run one tool call and return its tool_result block.

    Failures go back to Claude as an error result, so it can fix its SQL and retry.
    """
    result = {"type": "tool_result", "tool_use_id": block.id}
    try:
        result["content"] = dispatch(block.name, block.input, db_path)
    except (duckdb.Error, ValueError, TypeError, KeyError) as exc:
        result["content"] = f"{type(exc).__name__}: {exc}"
        result["is_error"] = True
    return result


def run_agent(user_message: str, db_path: str, model: str = "claude-opus-4-6") -> str:
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": user_message}]

    while True:
        response = client.messages.create(
            model=model,
            max_tokens=4096,
            tools=TOOLS,
            messages=messages,
        )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            return next(
                block.text for block in response.content if block.type == "text"
            )

        tool_results = [
            call_tool(block, db_path)
            for block in response.content
            if block.type == "tool_use"
        ]
        messages.append({"role": "user", "content": tool_results})


if __name__ == "__main__":
    db = os.environ.get("DB_PATH", "data/acme.duckdb")
    if len(sys.argv) < 2:
        print("Usage: uv run python src/analyst/agent.py '<question>'")
        sys.exit(1)

    print(run_agent(sys.argv[1], db))
