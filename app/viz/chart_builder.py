from pathlib import Path
from typing import Dict, List

import plotly.graph_objects as go


class ChartBuilder:
    """Minimal chart builder for Agent 2 outputs."""

    def build_ranking_chart(self, rows: List[Dict], title: str = "Ranking Results"):
        if not rows:
            raise ValueError("Cannot build ranking chart from empty rows")
        x_vals = [row.get("space_name", "") for row in rows]
        y_vals = [row.get("value", 0) for row in rows]
        bar_width = 0.45 if len(rows) == 1 else 0.7
        tick_angle = 0 if len(rows) <= 2 else -30
        fig = go.Figure(
            data=[
                go.Bar(
                    x=x_vals,
                    y=y_vals,
                    width=[bar_width] * len(rows),
                )
            ]
        )
        fig.update_layout(
            title=title,
            xaxis_title="Space",
            yaxis_title="Value",
            xaxis_tickangle=tick_angle,
            margin=dict(l=40, r=20, t=50, b=90 if len(rows) > 2 else 60),
        )
        return fig

    def build_trend_chart(self, rows: List[Dict], title: str = "Trend Results"):
        if not rows:
            raise ValueError("Cannot build trend chart from empty rows")
        x_vals = [row.get("start_time_utc") for row in rows]
        y_vals = [row.get("value", 0) for row in rows]
        fig = go.Figure(
            data=[
                go.Scatter(
                    x=x_vals,
                    y=y_vals,
                    mode="lines",
                    line=dict(width=3),
                )
            ]
        )
        fig.update_layout(
            title=title,
            xaxis_title="Time",
            yaxis_title="Value",
            margin=dict(l=40, r=20, t=50, b=60),
        )
        return fig

    @staticmethod
    def save_html(fig, output_path: str) -> str:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.write_html(str(path), include_plotlyjs="cdn")
        return str(path)
