"""Evidence charts and context for Twin Detective incident drill-down."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from app.db.duckdb_client import DuckDBClient
from app.detective.rules import VerifiedIncident


def _parse_ts(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def fetch_room_context(db: DuckDBClient, geometry_id: int) -> Dict[str, Any]:
    """Floor / building labels from spaces_dim when available."""
    rows = db.query(
        """
        SELECT building, floor, space_name, space_slug, portfolio_name
        FROM spaces_dim
        WHERE geometry_id = ?
        LIMIT 1
        """,
        [geometry_id],
    )
    if not rows:
        return {}
    r = rows[0]
    return {
        "building": r.get("building") or "",
        "floor": r.get("floor") or "",
        "space_name": r.get("space_name") or "",
        "space_slug": r.get("space_slug") or "",
        "portfolio_name": r.get("portfolio_name") or "",
    }


def fetch_metric_series(
    db: DuckDBClient,
    geometry_id: int,
    metric_name: str,
    aggregation: str,
    center_time: datetime,
    hours_before: int = 72,
    hours_after: int = 12,
) -> List[Dict[str, Any]]:
    """Hourly points for one metric around the incident timestamp."""
    start = center_time - timedelta(hours=hours_before)
    end = center_time + timedelta(hours=hours_after)
    rows = db.query(
        """
        SELECT
          start_time_utc AS start_time_utc,
          CAST(value AS DOUBLE) AS value,
          metric_name,
          aggregation
        FROM demo_metrics
        WHERE geometry_id = ?
          AND metric_name = ?
          AND aggregation = ?
          AND is_valid = TRUE
          AND start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
        ORDER BY start_time_utc
        """,
        [geometry_id, metric_name, aggregation, start.isoformat(), end.isoformat()],
    )
    return rows


def fetch_supporting_series(
    db: DuckDBClient,
    geometry_id: int,
    metric_name: Optional[str],
    aggregation: str,
    center_time: datetime,
) -> List[Dict[str, Any]]:
    if not metric_name:
        return []
    return fetch_metric_series(db, geometry_id, metric_name, aggregation, center_time)


def build_evidence_figure(
    primary: List[Dict[str, Any]],
    secondary: List[Dict[str, Any]],
    *,
    title: str,
    primary_label: str,
    secondary_label: str,
    incident_time: datetime,
) -> go.Figure:
    """One or two-panel time series with vertical line at incident time."""
    if secondary:
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.55, 0.45])
        px = [_parse_ts(r["start_time_utc"]) for r in primary]
        py = [float(r["value"]) for r in primary]
        fig.add_trace(
            go.Scatter(x=px, y=py, mode="lines", name=primary_label, line=dict(width=2)),
            row=1,
            col=1,
        )
        sx = [_parse_ts(r["start_time_utc"]) for r in secondary]
        sy = [float(r["value"]) for r in secondary]
        fig.add_trace(
            go.Scatter(x=sx, y=sy, mode="lines", name=secondary_label, line=dict(width=2, dash="dot")),
            row=2,
            col=1,
        )
        it = _parse_ts(incident_time)
        fig.add_vline(x=it, line_width=1, line_dash="dash", line_color="red", row="all", col=1)
        fig.update_layout(title=title, height=520, margin=dict(l=40, r=20, t=50, b=40), showlegend=True)
        fig.update_yaxes(title_text=str(primary_label), row=1, col=1)
        fig.update_yaxes(title_text=str(secondary_label), row=2, col=1)
        fig.update_xaxes(title_text="Time (local offset as stored)", row=2, col=1)
        return fig

    px = [_parse_ts(r["start_time_utc"]) for r in primary]
    py = [float(r["value"]) for r in primary]
    fig = go.Figure(
        data=[go.Scatter(x=px, y=py, mode="lines", name=primary_label, line=dict(width=2.5))]
    )
    it = _parse_ts(incident_time)
    fig.add_vline(x=it, line_width=1, line_dash="dash", line_color="red")
    fig.update_layout(
        title=title,
        xaxis_title="Time (local offset as stored)",
        yaxis_title=str(primary_label),
        height=400,
        margin=dict(l=40, r=20, t=50, b=60),
    )
    return fig


def verified_incident_to_dict(v: VerifiedIncident) -> Dict[str, Any]:
    return {
        "id": v.id,
        "title": v.title,
        "incident_type": v.incident_type,
        "room_name": v.room_name,
        "geometry_id": v.geometry_id,
        "time": v.time.isoformat() if hasattr(v.time, "isoformat") else str(v.time),
        "severity": v.severity,
        "confidence": v.confidence,
        "explanation": v.explanation,
        "recommended_action": v.recommended_action,
        "evidence": v.evidence,
        "primary_metric": v.primary_metric,
        "primary_aggregation": v.primary_aggregation,
        "supporting_metric": v.supporting_metric,
        "skeptic_verification": getattr(v, "skeptic_verification", "") or "",
    }


def evidence_table_rows(
    primary: List[Dict[str, Any]],
    limit: int = 12,
) -> List[Dict[str, Any]]:
    tail = primary[-limit:] if len(primary) > limit else primary
    out = []
    for r in tail:
        out.append(
            {
                "start_time_utc": str(r.get("start_time_utc")),
                "value": r.get("value"),
                "metric": r.get("metric_name"),
            }
        )
    return out
