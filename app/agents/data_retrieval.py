from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from app.db.duckdb_client import DuckDBClient
from app.schemas.intent_schema import FilterCondition, Intent


ALLOWED_METRICS = {"Occupancy", "co2", "temp", "humidity", "peopleCount"}
ALLOWED_AGGREGATIONS = {"mean", "max", "min"}
ALLOWED_TIME_GRAIN = {"hourly"}
ALLOWED_QUESTION_TYPES = {"ranking", "trend"}
ALLOWED_FILTER_FIELDS = {
    "name": "space_slug",
    "display_name": "space_name",
    "parent": "parent_name",
    "geometry_id": "geometry_id",
    "portfolio_name": "portfolio_name",
    "hierarchy_type": "hierarchy_type",
}
ALLOWED_FILTER_OPERATORS = {"=", "!=", "in", "not_in"}


@dataclass
class RetrievalResult:
    sql: str
    rows: List[Dict[str, Any]]
    note: str


class DataRetrievalAgent:
    """Agent 2: Intent -> safe SQL -> DuckDB query -> rows."""

    def __init__(self, db_client: DuckDBClient) -> None:
        self.db = db_client

    def run(self, intent: Intent) -> RetrievalResult:
        self._validate_intent(intent)
        if intent.question_type == "ranking":
            sql, params, note = self._build_ranking_query(intent)
        else:
            sql, params, note = self._build_trend_query(intent)

        rows = self.db.query(sql, params)
        return RetrievalResult(sql=sql, rows=rows, note=note)

    def _validate_intent(self, intent: Intent) -> None:
        if intent.metric not in ALLOWED_METRICS:
            raise ValueError(f"Unsupported metric: {intent.metric}")
        if intent.aggregation not in ALLOWED_AGGREGATIONS:
            raise ValueError(f"Unsupported aggregation: {intent.aggregation}")
        if intent.time_grain not in ALLOWED_TIME_GRAIN:
            raise ValueError(f"Unsupported time_grain: {intent.time_grain}")
        if intent.question_type not in ALLOWED_QUESTION_TYPES:
            raise ValueError("Agent 2 v1 supports only ranking and trend")
        for f in intent.filters:
            if f.field not in ALLOWED_FILTER_FIELDS:
                raise ValueError(f"Unsupported filter field: {f.field}")
            if f.operator not in ALLOWED_FILTER_OPERATORS:
                raise ValueError(f"Unsupported filter operator: {f.operator}")

    def _base_where(self, intent: Intent) -> Tuple[List[str], List[Any]]:
        clauses = [
            "metric_name = ?",
            "aggregation = ?",
            "frequency = 'hourly'",
            "is_valid = TRUE",
        ]
        params: List[Any] = [intent.metric, intent.aggregation]

        if intent.hierarchy_match_required:
            clauses.append("space_name IS NOT NULL AND space_name <> ''")

        if intent.time_range.start:
            clauses.append("start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)")
            params.append(intent.time_range.start)
        if intent.time_range.end:
            clauses.append("start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)")
            params.append(intent.time_range.end)

        for condition in intent.filters:
            filter_sql, filter_params = self._translate_filter(condition)
            clauses.append(filter_sql)
            params.extend(filter_params)

        return clauses, params

    def _translate_filter(self, condition: FilterCondition) -> Tuple[str, List[Any]]:
        column = ALLOWED_FILTER_FIELDS[condition.field]
        op = condition.operator

        if op in {"=", "!="}:
            return f"{column} {op} ?", [condition.value]

        values = condition.value if isinstance(condition.value, list) else [condition.value]
        if not values:
            raise ValueError(f"Empty values for operator {op}")
        placeholders = ",".join(["?"] * len(values))
        if op == "in":
            return f"{column} IN ({placeholders})", values
        return f"{column} NOT IN ({placeholders})", values

    def _build_ranking_query(self, intent: Intent) -> Tuple[str, List[Any], str]:
        where_clauses, params = self._base_where(intent)
        limit_value = 10
        order = "DESC"

        if intent.ranking:
            if intent.ranking.top_k is not None:
                limit_value = intent.ranking.top_k
                order = "DESC"
            elif intent.ranking.bottom_k is not None:
                limit_value = intent.ranking.bottom_k
                order = "ASC"
            else:
                order = "DESC" if intent.ranking.order == "desc" else "ASC"

        # v1 ranking semantics for dissertation demo:
        # We rank spaces by AVG(value) over the selected period after all filters
        # (metric, aggregation, time window, hierarchy match, and user filters).
        sql = f"""
        SELECT
          space_name,
          geometry_id,
          AVG(value) AS value
        FROM demo_metrics
        WHERE {' AND '.join(where_clauses)}
        GROUP BY space_name, geometry_id
        ORDER BY value {order}
        LIMIT {int(limit_value)}
        """
        note = (
            "ranking pattern: rank spaces by AVG(value) over selected period "
            "after metric/aggregation/time filters"
        )
        return sql.strip(), params, note

    def _build_trend_query(self, intent: Intent) -> Tuple[str, List[Any], str]:
        where_clauses, params = self._base_where(intent)
        sql = f"""
        SELECT
          start_time_utc,
          AVG(value) AS value
        FROM demo_metrics
        WHERE {' AND '.join(where_clauses)}
        GROUP BY start_time_utc
        ORDER BY start_time_utc
        """
        note = "trend pattern: aggregate hourly value over time with filters"
        return sql.strip(), params, note
