"""Plotly treemap for building → floor → room exploration."""

from typing import Any, Dict, List

import plotly.express as px
import plotly.graph_objects as go

from app.db.duckdb_client import DuckDBClient


def fetch_room_mean_by_space(
    db: DuckDBClient,
    metric_name: str,
    start_utc_iso: str,
    end_utc_iso: str,
    *,
    include_unmapped: bool,
) -> List[Dict[str, Any]]:
    """
    Room-level mean of `value` for hourly mean aggregation over the time window.
    Joins prepared metrics to spaces_dim for building / floor / room labels.
    """
    clauses = [
        "d.metric_name = ?",
        "d.aggregation = 'mean'",
        "d.frequency = 'hourly'",
        "d.is_valid = TRUE",
        "d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)",
        "d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)",
    ]
    params: List[Any] = [metric_name, start_utc_iso, end_utc_iso]
    if not include_unmapped:
        clauses.append("s.hierarchy_type <> 'unmapped_space'")

    where_sql = " AND ".join(clauses)
    sql = f"""
    SELECT
      s.building AS building,
      COALESCE(NULLIF(TRIM(s.floor), ''), '—') AS floor,
      s.space_name AS space_name,
      AVG(d.value) AS mean_value
    FROM demo_metrics d
    INNER JOIN spaces_dim s ON d.geometry_id = s.geometry_id
    WHERE {where_sql}
    GROUP BY s.geometry_id, s.building, s.floor, s.space_name
    ORDER BY s.building, s.floor, s.space_name
    """
    return db.query(sql, params)


def build_space_treemap(rows: List[Dict[str, Any]], metric_label: str, title: str = "Space explorer") -> go.Figure:
    """Treemap: building → floor → room; color and size by mean metric value."""
    if not rows:
        raise ValueError("Cannot build treemap from empty rows")

    import pandas as pd

    df = pd.DataFrame(rows)
    df["mean_value"] = pd.to_numeric(df["mean_value"], errors="coerce")
    df = df.dropna(subset=["mean_value"])
    if df.empty:
        raise ValueError("No numeric values for treemap")

    value_title = f"Mean {metric_label}"
    fig = px.treemap(
        df,
        path=["building", "floor", "space_name"],
        values="mean_value",
        color="mean_value",
        color_continuous_scale="Viridis",
        title=title,
    )
    fig.update_traces(
        textinfo="label+value+percent entry",
        hovertemplate="<b>%{label}</b><br>"
        + value_title
        + ": %{value:.2f}<br>%{percentEntry:.1%} of parent<extra></extra>",
    )
    fig.update_layout(margin=dict(l=10, r=10, t=50, b=10))
    fig.update_layout(coloraxis_colorbar_title_text=value_title)
    return fig
