"""Certified metrics: list them, and answer questions with them.

The definitions live in dbt/models/marts/_metrics.yml. MetricFlow turns a request
for metrics into SQL, and that SQL runs on the same sealed, read-only connection
as every other query. Claude picks metrics and filters but never writes SQL here.
"""

from functools import lru_cache
from pathlib import Path

from dbt_metricflow.cli.dbt_connectors.dbt_config_accessor import dbtArtifacts
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.render.duckdb_renderer import DuckDbSqlPlanRenderer
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from analyst.tools import fetch_rows

DBT_DIR = Path(__file__).resolve().parents[2] / "dbt"
OPERATORS = ("=", "!=", ">", ">=", "<", "<=")
MAX_ROWS = 200


class _DuckDbSqlOnly:
    """Tells MetricFlow to write DuckDB SQL. It has no connection, so it can't run any."""

    sql_engine_type = SqlEngine.DUCKDB
    sql_plan_renderer = DuckDbSqlPlanRenderer()


@lru_cache(maxsize=1)
def _load():
    manifest = dbtArtifacts.build_semantic_manifest_from_dbt_project_root(DBT_DIR)
    return manifest, MetricFlowEngine(SemanticManifestLookup(manifest), _DuckDbSqlOnly())


@lru_cache(maxsize=1)
def _dimensions() -> dict[str, dict]:
    """Every dimension by its full name, for example policy__region."""
    manifest, _ = _load()
    dimensions = {}
    for model in manifest.semantic_models:
        entity = next(e.name for e in model.entities if e.type.value == "primary")
        for dim in model.dimensions:
            dimensions[f"{entity}__{dim.name}"] = {
                "description": dim.description,
                "is_date": dim.type.value == "time",
            }
    return dimensions


@lru_cache(maxsize=1)
def list_metrics() -> list[dict]:
    """Return every certified metric with its definition and the dimensions it supports."""
    manifest, engine = _load()
    known = _dimensions()
    metrics = []
    for metric in manifest.metrics:
        available = {
            f"{d.entity_links[-1].element_name}__{d.name}" if d.entity_links else d.name
            for d in engine.simple_dimensions_for_metrics([metric.name])
        }
        metrics.append(
            {
                "name": metric.name,
                "description": metric.description,
                "dimensions": {
                    name: info["description"]
                    for name, info in known.items()
                    if name in available
                },
            }
        )
    return metrics


def _filter_sql(dimension: str, operator: str, value) -> str:
    """Build one filter from checked parts, so a value can't smuggle in SQL."""
    known = _dimensions()
    if dimension not in known:
        raise ValueError(f"Unknown dimension: {dimension}")
    if operator not in OPERATORS:
        raise ValueError(f"Unknown operator: {operator}. Use one of {OPERATORS}")
    text = str(value)
    if "{" in text or "}" in text:  # MetricFlow filters are templates
        raise ValueError("Filter values can't contain { or }")
    text = text.replace("'", "''")
    if known[dimension]["is_date"]:
        left = f"{{{{ TimeDimension('{dimension}', 'day') }}}}"
    else:
        left = f"{{{{ Dimension('{dimension}') }}}}"
    return f"{left} {operator} '{text}'"


def query_metrics(
    db_path: str,
    metrics: list[str],
    group_by: list[str] | None = None,
    filters: list[dict] | None = None,
    order_by: list[str] | None = None,
) -> dict:
    """Run certified metrics and return the SQL that was used and the rows."""
    manifest, engine = _load()
    names = {m.name for m in manifest.metrics}
    unknown = [m for m in metrics if m not in names]
    if unknown or not metrics:
        raise ValueError(f"Unknown metrics: {unknown}. Choose from {sorted(names)}")

    request = MetricFlowQueryRequest.create(
        metric_names=metrics,
        group_by_names=group_by or None,
        where_constraints=[
            _filter_sql(f["dimension"], f["operator"], f["value"]) for f in filters or []
        ],
        order_by_names=order_by or None,
        limit=MAX_ROWS,
    )
    try:
        sql = engine.explain(request).sql_statement.sql
    except Exception as exc:  # MetricFlow raises many types for a bad request
        raise ValueError(f"Can't answer that with these metrics: {exc}") from exc
    return {"sql": sql, "rows": fetch_rows(db_path, sql)}
