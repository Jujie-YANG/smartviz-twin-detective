#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from app.agents.data_retrieval import DataRetrievalAgent
from app.agents.query_interpretation import QueryInterpretationAgent
from app.agents.visualisation_insight import VisualisationInsightAgent
from app.db.duckdb_client import DuckDBClient
from app.viz.chart_builder import ChartBuilder


def to_dict(model_obj):
    return model_obj.model_dump() if hasattr(model_obj, "model_dump") else model_obj.dict()


def short(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def evaluate_question(
    item: Dict[str, Any],
    query_agent: QueryInterpretationAgent,
    retrieval_agent: DataRetrievalAgent,
    insight_agent: VisualisationInsightAgent,
    chart_builder: ChartBuilder,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": item.get("id"),
        "question": item.get("question"),
        "expected_question_type": item.get("expected_question_type"),
        "expected_metric": item.get("expected_metric"),
        "expected_has_filters": item.get("expected_has_filters"),
        "expected_should_return_rows": item.get("expected_should_return_rows"),
        "intent_ok": False,
        "retrieval_ok": False,
        "chart_ok": False,
        "summary_ok": False,
        "row_count": 0,
        "warnings": [],
        "notes": [],
    }

    # 1) Parse intent
    try:
        intent = query_agent.parse_question(item["question"])
        out["intent"] = to_dict(intent)
        out["intent_ok"] = True
    except Exception as exc:
        out["notes"].append(f"intent_error: {short(str(exc), 220)}")
        return out

    if out["intent"].get("question_type") != item.get("expected_question_type"):
        out["warnings"].append(
            f"question_type_mismatch: got={out['intent'].get('question_type')} expected={item.get('expected_question_type')}"
        )
    if out["intent"].get("metric") != item.get("expected_metric"):
        out["warnings"].append(
            f"metric_mismatch: got={out['intent'].get('metric')} expected={item.get('expected_metric')}"
        )
    expected_has_filters = item.get("expected_has_filters")
    if isinstance(expected_has_filters, bool):
        got_has_filters = bool(out["intent"].get("filters"))
        if got_has_filters != expected_has_filters:
            out["warnings"].append(
                f"filters_mismatch: got={got_has_filters} expected={expected_has_filters}"
            )

    # 2) Retrieve data (Agent 2 currently supports ranking/trend only)
    try:
        retrieval = retrieval_agent.run(intent)
        out["sql"] = retrieval.sql
        out["row_count"] = len(retrieval.rows)
        out["retrieval_ok"] = True
    except Exception as exc:
        out["notes"].append(f"retrieval_error: {short(str(exc), 220)}")
        return out

    expected_rows = item.get("expected_should_return_rows")
    if isinstance(expected_rows, bool):
        got_rows = out["row_count"] > 0
        if got_rows != expected_rows:
            out["warnings"].append(
                f"row_expectation_mismatch: got_has_rows={got_rows} expected_has_rows={expected_rows}"
            )

    # 3) Build chart (only when rows exist)
    if not retrieval.rows:
        out["chart_ok"] = True
    else:
        try:
            if intent.question_type == "ranking":
                fig = chart_builder.build_ranking_chart(retrieval.rows, title=item["question"])
                chart_type = "bar"
            else:
                fig = chart_builder.build_trend_chart(retrieval.rows, title=item["question"])
                chart_type = "line"
            _ = fig  # keep explicit for readability
            out["chart_ok"] = True
        except Exception as exc:
            out["notes"].append(f"chart_error: {short(str(exc), 220)}")
            return out

    # 4) Summary (skip only if retrieval failed, otherwise always try)
    try:
        if intent.question_type == "ranking":
            chart_type = "bar"
        else:
            chart_type = "line"
        summary = insight_agent.explain(intent, retrieval.rows, chart_type=chart_type)
        out["summary_preview"] = short(summary, 220)
        out["summary_ok"] = bool(summary and str(summary).strip())
    except Exception as exc:
        out["notes"].append(f"summary_error: {short(str(exc), 220)}")

    return out


def main():
    parser = argparse.ArgumentParser(description="Run lightweight evaluation for SmartViz assistant prototype.")
    parser.add_argument(
        "--questions",
        default="evaluation/test_questions.json",
        help="Path to evaluation questions JSON file",
    )
    parser.add_argument(
        "--dataset",
        default="data_prep/output/demo_metrics_filtered.csv",
        help="Prepared dataset CSV path",
    )
    parser.add_argument(
        "--show-intent",
        action="store_true",
        help="Print full parsed intent JSON per question",
    )
    args = parser.parse_args()

    q_path = Path(args.questions)
    d_path = Path(args.dataset)
    if not q_path.exists():
        raise FileNotFoundError(f"Questions file not found: {q_path}")
    if not d_path.exists():
        raise FileNotFoundError(f"Prepared dataset not found: {d_path}")

    with q_path.open("r", encoding="utf-8") as fh:
        questions: List[Dict[str, Any]] = json.load(fh)

    db = DuckDBClient(db_path=":memory:", dataset_csv_path=str(d_path))
    db.register_prepared_dataset()
    query_agent = QueryInterpretationAgent()
    retrieval_agent = DataRetrievalAgent(db)
    insight_agent = VisualisationInsightAgent()
    chart_builder = ChartBuilder()

    print("SmartViz lightweight evaluation")
    print(f"- questions: {len(questions)}")
    print(f"- dataset: {d_path}")
    print(f"- llm_summary_enabled: {bool(insight_agent.api_key)}")
    print("")

    results: List[Dict[str, Any]] = []
    for item in questions:
        r = evaluate_question(item, query_agent, retrieval_agent, insight_agent, chart_builder)
        results.append(r)

        is_pipeline_ok = r["intent_ok"] and r["retrieval_ok"] and r["chart_ok"] and r["summary_ok"]
        if not is_pipeline_ok:
            status = "FAILED"
        elif r["warnings"]:
            status = "WARN"
        else:
            status = "PASS"
        print(f"[{status}] {r['id']} - {r['question']}")
        print(f"  parse_ok={r['intent_ok']}")
        if r.get("intent"):
            intent = r["intent"]
            print(
                "  intent:"
                f" type={intent.get('question_type')}, metric={intent.get('metric')},"
                f" aggregation={intent.get('aggregation')}"
            )
        print(
            "  pipeline:"
            f" retrieval_ok={r['retrieval_ok']}, row_count={r['row_count']},"
            f" chart_ok={r['chart_ok']}, summary_ok={r['summary_ok']}"
        )
        if args.show_intent and r.get("intent"):
            print("  parsed_intent_json:")
            print("  " + json.dumps(r["intent"], ensure_ascii=True))
        if r.get("summary_preview"):
            print(f"  summary: {r['summary_preview']}")
        if r["warnings"]:
            for w in r["warnings"]:
                print(f"  warning: {w}")
        if r["notes"]:
            for n in r["notes"]:
                print(f"  note: {n}")
        print("")

    total = len(results)
    passed = sum(
        1
        for r in results
        if r["intent_ok"] and r["retrieval_ok"] and r["chart_ok"] and r["summary_ok"] and not r["warnings"]
    )
    failed = sum(
        1
        for r in results
        if not (r["intent_ok"] and r["retrieval_ok"] and r["chart_ok"] and r["summary_ok"])
    )
    warnings = sum(
        1
        for r in results
        if (r["intent_ok"] and r["retrieval_ok"] and r["chart_ok"] and r["summary_ok"] and r["warnings"])
    )

    print("Evaluation totals")
    print(f"- total_tests: {total}")
    print(f"- passed: {passed}")
    print(f"- failed: {failed}")
    print(f"- warnings: {warnings}")

    db.close()


if __name__ == "__main__":
    main()
