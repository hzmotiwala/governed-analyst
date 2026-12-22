import json
import os
import sys

import anthropic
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


def dispatch(tool_name: str, tool_input: dict, db_path: str) -> str:
    if tool_name == "get_schema":
        return json.dumps(get_schema(db_path))
    if tool_name == "run_sql":
        return json.dumps(run_sql(db_path, tool_input["sql"]))
    raise ValueError(f"Unknown tool: {tool_name}")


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

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result = dispatch(block.name, block.input, db_path)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result,
            })

        messages.append({"role": "user", "content": tool_results})


if __name__ == "__main__":
    db = os.environ.get("DB_PATH", "data/acme.duckdb")
    if len(sys.argv) < 2:
        print("Usage: uv run python src/analyst/agent.py '<question>'")
        sys.exit(1)

    print(run_agent(sys.argv[1], db))
