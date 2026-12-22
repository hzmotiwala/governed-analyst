"""Who can see what. Checked in code before any query runs, never left to the prompt."""

from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    title: str
    summary: str
    region: str | None = None  # None means every region
    hidden_dimensions: frozenset[str] = frozenset()


USERS = {
    "cfo": User(
        title="CFO",
        summary="Sees every region and policy holder names.",
    ),
    "texas_manager": User(
        title="Texas claims manager",
        summary="Sees Texas only.",
        region="TX",
    ),
    "analyst": User(
        title="Analyst",
        summary="Sees every region, but not who the policy holders are.",
        hidden_dimensions=frozenset({"policy__policy_holder_name", "policy__policy_holder_id"}),
    ),
}
