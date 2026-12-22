"""The agent loop: Claude asks for tools, we run them, until it has an answer.

There are two modes. "governed" can only use certified metrics. "baseline" writes
its own SQL, and exists so the two can be compared. Permissions apply to governed
mode only, so baseline mode must never be offered to users.
"""

import argparse
import datetime
import decimal
import json
import os
from dataclasses import dataclass, field

import anthropic
import duckdb
from dotenv import load_dotenv

load_dotenv()

from analyst.access import USERS, User
from analyst.metrics import OPERATORS, list_metrics, query_metrics
from analyst.tools import get_schema, run_sql


DEFAULT_MODEL = "claude-sonnet-5-6"
MAX_TURNS = 10
# Dollars per million tokens: input, output, cache write, cache read.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}

BASELINE_TOOLS = [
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

GOVERNED_TOOLS = [
    {
        "name": "list_metrics",
        "description": (
            "Return every certified metric with its definition and the dimensions "
            "it can be grouped or filtered by. Call this first."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "query_metrics",
        "description": (
            "Compute one or more certified metrics. Use only metric and dimension "
            "names returned by list_metrics. Returns the rows and the SQL that ran."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "metrics": {"type": "array", "items": {"type": "string"}},
                "group_by": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Dimensions to group by. Add __month, __quarter or __year to "
                        "a date dimension to group by that period."
                    ),
                },
                "filters": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "dimension": {"type": "string"},
                            "operator": {"type": "string", "enum": list(OPERATORS)},
                            "value": {
                                "type": "string",
                                "description": "Text, a number, or a date as YYYY-MM-DD.",
                            },
                        },
                        "required": ["dimension", "operator", "value"],
                    },
                },
                "order_by": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Metrics or dimensions to sort by. Put - first for descending.",
                },
            },
            "required": ["metrics"],
        },
    },
]

GOVERNED_PROMPT = """\
You answer questions about an insurance company's data using certified metrics only.

- Get every number from query_metrics. Never estimate one or work one out from memory.
- If no certified metric answers the question, start with "I can't answer that" and name the \
closest metric you do have. Don't answer a different question as if it were the one asked.
- If the question is ambiguous, pick the closest certified metric and say how it is defined.
- Results cover only the regions this user can see. If "regions" isn't "all", say which \
region the answer covers.
- Answer in one to three sentences, or a small table for several rows. Name the metric you used."""

BASELINE_PROMPT = """\
You answer questions about an insurance company's data by writing DuckDB SQL.

- Read the schema first, then query. Get every number from a query result.
- If the data can't answer the question, start with "I can't answer that" and say why.
- Answer in one to three sentences, or a small table for several rows."""

MODES = {
    "governed": (GOVERNED_PROMPT, GOVERNED_TOOLS),
    "baseline": (BASELINE_PROMPT, BASELINE_TOOLS),
}


@dataclass
class Step:
    """One tool call: what Claude asked for and what came back."""

    tool: str
    input: dict
    output: str
    is_error: bool = False


@dataclass
class AgentResult:
    answer: str
    model: str
    steps: list[Step] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def cost(self) -> float:
        """What this answer cost, in dollars."""
        price_in, price_out, price_write, price_read = PRICES[self.model]
        return (
            self.input_tokens * price_in
            + self.output_tokens * price_out
            + self.cache_write_tokens * price_write
            + self.cache_read_tokens * price_read
        ) / 1e6


def _json_default(obj):
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return obj.isoformat()
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def dispatch(tool_name: str, tool_input: dict, db_path: str, user: User) -> str:
    if tool_name == "get_schema":
        return json.dumps(get_schema(db_path), default=_json_default)
    if tool_name == "run_sql":
        return json.dumps(run_sql(db_path, tool_input["sql"]), default=_json_default)
    if tool_name == "list_metrics":
        return json.dumps(list_metrics(user))
    if tool_name == "query_metrics":
        return json.dumps(query_metrics(db_path, user, **tool_input), default=_json_default)
    raise ValueError(f"Unknown tool: {tool_name}")


def call_tool(block, db_path: str, user: User) -> dict:
    """Run one tool call and return its tool_result block.

    Failures go back to Claude as an error result, so it can fix its SQL and retry.
    """
    result = {"type": "tool_result", "tool_use_id": block.id}
    try:
        result["content"] = dispatch(block.name, block.input, db_path, user)
    except (duckdb.Error, ValueError, TypeError, KeyError) as exc:
        result["content"] = f"{type(exc).__name__}: {exc}"
        result["is_error"] = True
    return result


def run_agent(
    question: str,
    db_path: str,
    mode: str = "governed",
    model: str = DEFAULT_MODEL,
    user: User = USERS["cfo"],
) -> AgentResult:
    system, tools = MODES[mode]
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": question}]
    result = AgentResult(answer="", model=model)

    for _ in range(MAX_TURNS):
        response = client.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            tools=tools,
            messages=messages,
            cache_control={"type": "ephemeral"},
        )
        result.input_tokens += response.usage.input_tokens
        result.output_tokens += response.usage.output_tokens
        result.cache_read_tokens += response.usage.cache_read_input_tokens or 0
        result.cache_write_tokens += response.usage.cache_creation_input_tokens or 0

        if response.stop_reason != "tool_use":
            text = "".join(b.text for b in response.content if b.type == "text")
            result.answer = text or "I couldn't answer that question."
            return result

        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            tool_result = call_tool(block, db_path, user)
            tool_results.append(tool_result)
            result.steps.append(
                Step(
                    tool=block.name,
                    input=block.input,
                    output=tool_result["content"],
                    is_error=tool_result.get("is_error", False),
                )
            )
        messages.append({"role": "user", "content": tool_results})

    result.answer = f"I stopped after {MAX_TURNS} steps without reaching an answer."
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask a question about the insurance data.")
    parser.add_argument("question")
    parser.add_argument("--mode", choices=list(MODES), default="governed")
    parser.add_argument("--user", choices=list(USERS), default="cfo", help="governed mode only")
    parser.add_argument("--model", choices=list(PRICES), default=DEFAULT_MODEL)
    args = parser.parse_args()
    db_path = os.environ.get("DB_PATH", "data/acme.duckdb")
    print(run_agent(args.question, db_path, args.mode, args.model, USERS[args.user]).answer)


if __name__ == "__main__":
    main()
