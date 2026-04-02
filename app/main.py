from pathlib import Path
from pprint import pprint

from app.agents.data_retrieval import DataRetrievalAgent
from app.agents.visualisation_insight import VisualisationInsightAgent
from app.db.duckdb_client import DuckDBClient
from app.schemas.intent_schema import FilterCondition, Intent, RankingSpec, TimeRange
from app.viz.chart_builder import ChartBuilder


def print_result(title: str, intent: Intent):
    print("\n" + "=" * 90)
    print(title)
    print("- Intent:")
    payload = intent.model_dump() if hasattr(intent, "model_dump") else intent.dict()
    pprint(payload)


def run_smoke_test():
    dataset_path = Path("data_prep/output/demo_metrics_filtered.csv")
    if not dataset_path.exists():
        raise FileNotFoundError(
            f"Prepared dataset not found at {dataset_path}. "
            "Run data_prep/prepare_demo_dataset.py first."
        )

    db = DuckDBClient(db_path=":memory:", dataset_csv_path=str(dataset_path))
    db.register_prepared_dataset()
    agent = DataRetrievalAgent(db)
    chart_builder = ChartBuilder()
    insight_agent = VisualisationInsightAgent()

    try:
        row_count = db.query("SELECT COUNT(*) AS cnt FROM demo_metrics")[0]["cnt"]
        metrics_rows = db.query("SELECT DISTINCT metric_name FROM demo_metrics ORDER BY metric_name")
        metrics = [row["metric_name"] for row in metrics_rows]
        space_count = db.query(
            "SELECT COUNT(DISTINCT space_name) AS cnt FROM demo_metrics WHERE space_name IS NOT NULL AND space_name <> ''"
        )[0]["cnt"]
        trend_start = "2025-04-10T00:00:00+00:00"
        trend_end = "2025-04-12T23:59:59+00:00"
        trend_room_rule = (
            "Choose room with Occupancy/mean in trend window, at least 24 points, "
            "at least 1 non-zero value, highest AVG(value)."
        )
        sample_room_row = db.query(
            """
            SELECT
              space_name,
              AVG(value) AS avg_value,
              COUNT(*) AS row_count,
              SUM(CASE WHEN value > 0 THEN 1 ELSE 0 END) AS non_zero_count
            FROM demo_metrics
            WHERE metric_name = 'Occupancy'
              AND aggregation = 'mean'
              AND frequency = 'hourly'
              AND is_valid = TRUE
              AND space_name IS NOT NULL
              AND space_name <> ''
              AND start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
              AND start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
            GROUP BY space_name
            HAVING COUNT(*) >= 24
               AND SUM(CASE WHEN value > 0 THEN 1 ELSE 0 END) > 0
            ORDER BY avg_value DESC
            LIMIT 1
            """,
            [trend_start, trend_end],
        )
        if not sample_room_row:
            # Fallback: still pick a valid room if no room has non-zero values in this window.
            fallback = db.query(
                """
                SELECT space_name
                FROM demo_metrics
                WHERE metric_name = 'Occupancy'
                  AND aggregation = 'mean'
                  AND frequency = 'hourly'
                  AND is_valid = TRUE
                  AND space_name IS NOT NULL
                  AND space_name <> ''
                ORDER BY space_name
                LIMIT 1
                """
            )
            if not fallback:
                raise RuntimeError("No available Occupancy room found for trend smoke test.")
            sample_room = fallback[0]["space_name"]
            trend_room_stats = {"avg_value": None, "row_count": None, "non_zero_count": None}
        else:
            sample_room = sample_room_row[0]["space_name"]
            trend_room_stats = {
                "avg_value": sample_room_row[0]["avg_value"],
                "row_count": sample_room_row[0]["row_count"],
                "non_zero_count": sample_room_row[0]["non_zero_count"],
            }

        print("\n" + "=" * 90)
        print("DATASET VALIDATION")
        print("- Dataset loaded successfully: True")
        print(f"- Row count: {row_count}")
        print(f"- Available metrics: {metrics}")
        print(f"- Unique spaces: {space_count}")
        print(f"- Trend room selection rule: {trend_room_rule}")
        print(f"- Chosen sample room (trend test): {sample_room}")
        print(
            "- Chosen room stats (trend window): "
            f"avg={trend_room_stats['avg_value']}, rows={trend_room_stats['row_count']}, "
            f"non_zero_points={trend_room_stats['non_zero_count']}"
        )

        ranking_intent = Intent(
            question_type="ranking",
            metric="Occupancy",
            aggregation="mean",
            time_grain="hourly",
            time_range=TimeRange(
                start="2025-04-01T00:00:00+00:00",
                end="2025-04-30T23:59:59+00:00",
            ),
            ranking=RankingSpec(top_k=5),
            user_question="Busiest room in April 2025",
        )
        ranking_result = agent.run(ranking_intent)
        print_result("RANKING TEST", ranking_intent)
        print("- SQL:")
        print(ranking_result.sql)
        print("- Note:")
        print(ranking_result.note)
        print("- First rows:")
        pprint(ranking_result.rows[:5])
        ranking_chart = chart_builder.build_ranking_chart(
            ranking_result.rows, title="Busiest Rooms - April 2025 (Average Occupancy)"
        )
        ranking_chart_path = chart_builder.save_html(ranking_chart, "output/ranking_chart.html")
        print(f"- Ranking chart saved: {ranking_chart_path}")
        ranking_explanation = insight_agent.explain(ranking_intent, ranking_result.rows, chart_type="bar")
        print("- Explanation:")
        print(ranking_explanation)

        trend_intent = Intent(
            question_type="trend",
            metric="Occupancy",
            aggregation="mean",
            time_grain="hourly",
            time_range=TimeRange(
                start=trend_start,
                end=trend_end,
            ),
            filters=[
                FilterCondition(
                    field="display_name",
                    operator="=",
                    value=sample_room,
                )
            ],
            user_question=f"Occupancy trend for {sample_room} over a short period",
        )
        trend_result = agent.run(trend_intent)
        print_result("TREND TEST", trend_intent)
        print("- SQL:")
        print(trend_result.sql)
        print("- Note:")
        print(trend_result.note)
        print("- First rows:")
        pprint(trend_result.rows[:5])
        trend_chart = chart_builder.build_trend_chart(
            trend_result.rows, title=f"Occupancy Trend - {sample_room}"
        )
        trend_chart_path = chart_builder.save_html(trend_chart, "output/trend_chart.html")
        print(f"- Trend chart saved: {trend_chart_path}")
        trend_explanation = insight_agent.explain(trend_intent, trend_result.rows, chart_type="line")
        print("- Explanation:")
        print(trend_explanation)

    finally:
        db.close()


if __name__ == "__main__":
    run_smoke_test()
