"""Permission tests: what each user can and can't get out of query_metrics."""

import pytest

from analyst.access import USERS
from analyst.metrics import list_metrics, query_metrics

CFO, TEXAS, ANALYST = USERS["cfo"], USERS["texas_manager"], USERS["analyst"]
HOLDER = "policy__policy_holder_name"


def test_texas_manager_sees_only_texas(demo_db):
    metrics = ["claim_count", "total_loss", "premium", "policy_count", "loss_ratio"]
    everyone = query_metrics(demo_db, CFO, metrics, group_by=["policy__region"])["rows"]
    assert {row["policy__region"] for row in everyone} == {"TX", "FL", "CA", "NY"}

    texas = query_metrics(demo_db, TEXAS, metrics, group_by=["policy__region"])
    assert texas["regions"] == "TX"
    assert texas["rows"] == [row for row in everyone if row["policy__region"] == "TX"]

    totals = query_metrics(demo_db, TEXAS, metrics)["rows"][0]
    assert totals == {k: v for k, v in texas["rows"][0].items() if k != "policy__region"}


def test_texas_manager_cannot_ask_for_another_region(demo_db):
    florida = [{"dimension": "policy__region", "operator": "=", "value": "FL"}]
    rows = query_metrics(
        demo_db, TEXAS, ["claim_count"], group_by=["policy__policy_number"], filters=florida
    )["rows"]
    assert rows == []


def test_cfo_sees_policy_holder_names(demo_db):
    rows = query_metrics(demo_db, CFO, ["premium"], group_by=[HOLDER])["rows"]
    assert all(row[HOLDER] for row in rows)


@pytest.mark.parametrize(
    "request_",
    [
        {"group_by": [HOLDER]},
        {"group_by": ["policy__policy_holder_id"]},
        {"group_by": ["claim__policy__policy_holder_name"]},
        {"group_by": [f"Dimension('{HOLDER}')"]},
        {"group_by": [HOLDER.upper()]},
        {"filters": [{"dimension": HOLDER, "operator": "=", "value": "Ana Dunn"}]},
        {"order_by": [HOLDER]},
    ],
)
def test_analyst_cannot_reach_policy_holders(demo_db, request_):
    with pytest.raises(ValueError):
        query_metrics(demo_db, ANALYST, ["total_loss"], **request_)


def test_hidden_dimensions_are_not_listed():
    assert not any(HOLDER in m["dimensions"] for m in list_metrics(ANALYST))
    assert any(HOLDER in m["dimensions"] for m in list_metrics(CFO))


def test_date_periods_work(demo_db):
    rows = query_metrics(demo_db, CFO, ["claim_count"], group_by=["claim__open_date__year"])["rows"]
    assert len(rows) > 2
