"""Tests for analyst.metrics. Expected numbers come from the public benchmark's own SQL."""

import pytest

from analyst.access import USERS
from analyst.metrics import list_metrics, query_metrics
from analyst.tools import get_schema


CFO = USERS["cfo"]


@pytest.mark.parametrize(
    "metric, expected",
    [
        ("policy_count", 2),
        ("claim_count", 2),
        ("total_loss", 13600),
        ("incurred_loss", 6600),
        ("average_loss_per_claim", 6800),
        ("average_premium_per_policy", 49000),
        ("premium", 98000),
        ("average_days_to_settle", 20.5),
        ("loss_ratio", 0.68),
    ],
)
def test_metric_matches_benchmark(acme_db, metric, expected):
    rows = query_metrics(acme_db, CFO, [metric])["rows"]
    assert rows == [{metric: pytest.approx(expected)}]


def test_group_by_and_filter(acme_db):
    rows = query_metrics(
        acme_db,
        CFO,
        ["total_loss"],
        group_by=["claim__claim_number"],
        filters=[{"dimension": "claim__open_date", "operator": ">=", "value": "2019-03-01"}],
    )["rows"]
    assert rows == [{"claim__claim_number": 12312702, "total_loss": 9000}]


def test_every_metric_lists_its_dimensions(acme_db):
    metrics = {m["name"]: m for m in list_metrics(CFO)}
    assert "policy__region" in metrics["loss_ratio"]["dimensions"]
    assert all(m["description"] and m["dimensions"] for m in metrics.values())


@pytest.mark.parametrize(
    "request_",
    [
        {"metrics": ["made_up"]},
        {"metrics": []},
        {"metrics": ["premium"], "group_by": ["claim__catastrophe"]},
        {"metrics": ["premium"], "group_by": ["policy__region'); DROP TABLE x"]},
    ],
)
def test_bad_requests_are_rejected(acme_db, request_):
    with pytest.raises(ValueError):
        query_metrics(acme_db, CFO, **request_)


@pytest.mark.parametrize(
    "filter_",
    [
        {"dimension": "made_up", "operator": "=", "value": "1"},
        {"dimension": "policy__region", "operator": "OR 1=1 --", "value": "TX"},
        {"dimension": "policy__region", "operator": "=", "value": "{{ 7 * 7 }}"},
    ],
)
def test_unsafe_filters_are_rejected(acme_db, filter_):
    with pytest.raises(ValueError):
        query_metrics(acme_db, CFO, ["claim_count"], filters=[filter_])


def test_quotes_in_a_filter_value_stay_text(acme_db):
    filters = [{"dimension": "policy__region", "operator": "=", "value": "x' OR '1'='1"}]
    rows = query_metrics(acme_db, CFO, ["claim_count"], filters=filters)["rows"]
    assert rows in ([], [{"claim_count": None}], [{"claim_count": 0}])


def test_baseline_schema_hides_the_metric_tables(acme_db):
    """Baseline mode must work from the raw tables, or the comparison isn't fair."""
    tables = {row["table"] for row in get_schema(acme_db)}
    assert "Claim" in tables
    assert not tables & {"fct_claims", "fct_premiums", "dim_policies"}
