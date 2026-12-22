"""The web app: `uv run streamlit run streamlit_app.py`."""

import json
import os
import sys
from pathlib import Path

import anthropic
import streamlit as st

# Run from source, so the app also works where the package isn't installed.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from analyst.access import USERS
from analyst.agent import run_agent
from analyst.data import DEMO_DB, build_demo
from analyst.limits import DailyBudget

REPO = "https://github.com/hzmotiwala/governed-analyst"
QUESTIONS_PER_VISIT = 10
MAX_QUESTION_LENGTH = 300
EXAMPLES = [
    "What is the loss ratio by state?",
    "Which policy holder has the highest total loss?",
    "How did claim count change by year?",
    "How satisfied are our customers?",
]


@st.cache_resource(show_spinner="Building the sample database. This takes about 15 seconds.")
def get_database() -> str:
    build_demo()
    return str(DEMO_DB)


@st.cache_resource
def get_budget() -> DailyBudget:
    return DailyBudget(
        dollars=float(os.environ.get("DAILY_BUDGET_USD", "3")),
        questions=int(os.environ.get("DAILY_QUESTIONS", "200")),
    )


def plain(text: str) -> str:
    """Stop Streamlit from reading dollar signs as math."""
    return text.replace("$", "\\$")


def show_work(result) -> None:
    """Show each query the agent ran, with its rows and SQL."""
    for step in result.steps:
        if step.tool != "query_metrics":
            continue
        if step.is_error:
            st.caption("The agent tried a query that wasn't allowed or didn't work:")
            st.code(step.output, language=None, wrap_lines=True)
            continue
        output = json.loads(step.output)
        st.markdown("**Metrics:** " + ", ".join(f"`{m}`" for m in step.input["metrics"]))
        st.markdown(f"**Regions this user can see:** {output['regions']}")
        st.dataframe(output["rows"], hide_index=True)
        st.code(output["sql"], language="sql")


def answer(question: str, user_key: str) -> None:
    asked = st.session_state.get("asked", 0)
    if asked >= QUESTIONS_PER_VISIT:
        st.warning(f"That's the limit of {QUESTIONS_PER_VISIT} questions per visit. To ask more, run it yourself from [GitHub]({REPO}).")
        return
    budget = get_budget()
    if not budget.try_start():
        st.warning(f"The app has used its budget for today. Come back tomorrow, or run it yourself from [GitHub]({REPO}).")
        return
    st.session_state["asked"] = asked + 1

    try:
        with st.spinner("Looking it up..."):
            result = run_agent(question, get_database(), user=USERS[user_key])
    except anthropic.APIError:
        st.error("Claude isn't available right now. Try again in a minute.")
        return
    budget.add_cost(result.cost)
    st.session_state["last"] = (question, user_key, result)


st.set_page_config(page_title="Governed Analyst", page_icon=":material/query_stats:")
st.title("Governed Analyst")
st.write(
    "Ask about an insurance company's data in plain English. The AI can only answer with "
    "certified metrics, says so when it can't, and never shows you more than your role allows."
)

user_key = st.segmented_control(
    "Ask as",
    options=list(USERS),
    format_func=lambda key: USERS[key].title,
    default="cfo",
    required=True,
)
st.caption(USERS[user_key].summary)

picked = None
columns = st.columns(2)
for i, example in enumerate(EXAMPLES):
    if columns[i % 2].button(example, width="stretch"):
        picked = example

with st.form("ask", border=False):
    typed = st.text_input(
        "Your question", max_chars=MAX_QUESTION_LENGTH, placeholder="What was our total premium in 2023?"
    )
    submitted = st.form_submit_button("Ask", type="primary")

question = picked or (typed.strip() if submitted else None)
if question:
    st.session_state.pop("last", None)
    answer(question, user_key)

if "last" in st.session_state:
    last_question, last_user, result = st.session_state["last"]
    with st.container(border=True):
        st.caption(f"{USERS[last_user].title} asked: {plain(last_question)}")
        st.markdown(plain(result.answer))
        with st.expander("How it got this answer"):
            show_work(result)

st.divider()
st.caption(
    f"The people, policies and claims are made up. Questions are sent to Claude, so don't enter "
    f"anything private. [Source code]({REPO})"
)
