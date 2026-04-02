from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import os
import sys

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from app.agents.data_retrieval import DataRetrievalAgent
from app.agents.data_retrieval import ALLOWED_METRICS as RETRIEVAL_ALLOWED_METRICS
from app.agents.query_interpretation import QueryInterpretationAgent
from app.agents.visualisation_insight import VisualisationInsightAgent
from app.db.duckdb_client import DuckDBClient
from app.paths_config import resolve_prepared_csv_paths
from app.detective.evidence import (
    build_evidence_figure,
    evidence_table_rows,
    fetch_metric_series,
    fetch_room_context,
    fetch_supporting_series,
    format_demo_room_label,
    format_demo_where_body,
    is_demo_unmapped_context,
    is_geometry_mapped_in_hierarchy,
    verified_incident_to_dict,
)
from app.detective.presentation import prepare_for_demo
from app.detective.rules import DetectiveThresholds
from app.detective.scanner import TwinDetectiveScanner
from app.viz.chart_builder import ChartBuilder
from app.viz.treemap_explorer import build_space_treemap
from app.viz.treemap_explorer import fetch_room_mean_by_space


DATASET_PATH, SPACES_DIM_PATH = resolve_prepared_csv_paths(ROOT_DIR)

# Map Twin Detective primary metric → Explore-by-floor metric (allowed set)
_EXPLORER_METRIC_MAP = {
    "Occupancy": "Occupancy",
    "co2": "co2",
    "temp": "temp",
    "humidity": "humidity",
    "peopleCount": "peopleCount",
    "batteryLevel": "temp",
}


def _parse_incident_time(iso_s: str) -> datetime:
    s = str(iso_s).replace("Z", "+00:00")
    return datetime.fromisoformat(s)


def _severity_badge_markdown(severity: str) -> str:
    colors = {"high": "#922b21", "medium": "#b9770e", "low": "#1e8449"}
    bg = colors.get(severity, "#515a5a")
    return (
        f'<span style="background:{bg};color:#fff;padding:3px 10px;border-radius:6px;'
        f'font-size:12px;font-weight:600;">{severity.upper()}</span>'
    )


def render_twin_detective(db: DuckDBClient):
    """Twin Detective: Sentinel + Skeptic scan, top live incidents, evidence drill-down."""
    st.markdown("## Twin Detective")
    st.markdown(
        "*Twin Detective continuously scans building telemetry, verifies suspicious signals, "
        "and surfaces the most important incidents.*"
    )

    if "twin_alert_history" not in st.session_state:
        st.session_state.twin_alert_history = []
    if "twin_last_scan" not in st.session_state:
        st.session_state.twin_last_scan = None
    if "twin_incidents" not in st.session_state:
        st.session_state.twin_incidents = []
    if "twin_incidents_full" not in st.session_state:
        st.session_state.twin_incidents_full = []

    with st.expander("Thresholds (optional tuning)", expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            ah = st.slider("After-hours occupancy min (mean)", 0.08, 0.35, 0.18, 0.01, key="th_ah")
        with c2:
            co2_abs = st.slider("CO₂ candidate (ppm)", 700.0, 1600.0, 1150.0, 25.0, key="th_co2a")
            co2_ver = st.slider("CO₂ sustained (ppm)", 600.0, 1200.0, 950.0, 25.0, key="th_co2v")
        with c3:
            t_lo = st.slider("Comfort low (°C)", 16.0, 22.0, 18.0, 0.5, key="th_tl")
            t_hi = st.slider("Comfort high (°C)", 22.0, 30.0, 26.0, 0.5, key="th_th")
        with c4:
            bat = st.slider("Battery low (V)", 2.4, 2.9, 2.52, 0.01, key="th_bat")
            lookback = st.slider("Lookback (days)", 3, 21, 10, 1, key="th_lb")

    row_ctrl = st.columns([1, 1, 2])
    with row_ctrl[0]:
        scan = st.button("Scan now", type="primary", use_container_width=True, key="twin_scan_btn")
    with row_ctrl[1]:
        if st.session_state.twin_last_scan:
            st.caption("**Last scanned**")
            st.caption(st.session_state.twin_last_scan.strftime("%Y-%m-%d %H:%M UTC"))
        else:
            st.caption("**Last scanned** —")
    with row_ctrl[2]:
        st.caption("Sentinel proposes candidates · **Skeptic** confirms with extra rows, baselines, and cross-checks.")

    if scan:
        th = DetectiveThresholds(
            after_hours_occ_min=float(ah),
            co2_absolute_ppm=float(co2_abs),
            co2_verify_ppm=float(co2_ver),
            temp_comfort_low=float(t_lo),
            temp_comfort_high=float(t_hi),
            battery_low_volts=float(bat),
            scan_lookback_days=int(lookback),
        )
        try:
            scanner = TwinDetectiveScanner(db, th)
            verified = scanner.scan()
            live, full = prepare_for_demo(
                verified,
                top_n=5,
                dedupe_window_hours=72.0,
                prefer_mapped_geometry=True,
                geometry_is_mapped=lambda gid: is_geometry_mapped_in_hierarchy(db, gid),
            )
            st.session_state.twin_incidents = [verified_incident_to_dict(x) for x in live]
            st.session_state.twin_incidents_full = [verified_incident_to_dict(x) for x in full]
            st.session_state.twin_last_scan = datetime.now(timezone.utc)
            batch_ts = st.session_state.twin_last_scan.isoformat()
            for inc in full:
                d = verified_incident_to_dict(inc)
                _hctx = fetch_room_context(db, int(inc.geometry_id))
                _hr = format_demo_room_label(_hctx, int(inc.geometry_id), str(inc.room_name))
                st.session_state.twin_alert_history.append(
                    {
                        "scanned_at": batch_ts[:19],
                        "title": d["title"],
                        "room_name": _hr,
                        "severity": d["severity"],
                        "confidence": d["confidence"],
                        "id": d["id"],
                    }
                )
            st.session_state.twin_alert_history = st.session_state.twin_alert_history[-300:]
        except Exception as exc:
            st.error("Twin Detective scan failed.")
            st.caption(str(exc))

    incidents = st.session_state.twin_incidents or []
    n_full = len(st.session_state.twin_incidents_full or [])

    st.markdown("### Live incidents")
    if not incidents:
        st.info("Click **Scan now** to analyze the latest prepared data window.")
    else:
        st.caption(
            f"Showing **{len(incidents)}** priority incident(s)"
            + (f" (of **{n_full}** verified after de-duplication)." if n_full else ".")
        )
        summary_rows = []
        for x in incidents:
            _ctx = fetch_room_context(db, int(x["geometry_id"]))
            _where = format_demo_room_label(_ctx, int(x["geometry_id"]), str(x.get("room_name") or ""))
            summary_rows.append(
                {
                    "Severity": x["severity"],
                    "Confidence": f"{x['confidence']:.0%}",
                    "What": x["title"],
                    "Where": _where,
                    "When": x["time"][:16].replace("T", " "),
                }
            )
        st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

        ids = [x["id"] for x in incidents]
        labels = {}
        for x in incidents:
            _ctx = fetch_room_context(db, int(x["geometry_id"]))
            _lbl = format_demo_room_label(_ctx, int(x["geometry_id"]), str(x.get("room_name") or ""))
            labels[x["id"]] = f"{x['title']} · {_lbl}"
        pick = st.selectbox(
            "Detail",
            options=ids,
            format_func=lambda i: labels.get(i, i),
            key="twin_pick",
        )

        sel = next((x for x in incidents if x["id"] == pick), None)
        if sel:
            st.markdown("### Incident detail")
            h1, h2 = st.columns([3, 1])
            with h1:
                st.markdown(f"#### {sel['title']}")
            with h2:
                st.markdown(_severity_badge_markdown(sel["severity"]), unsafe_allow_html=True)
                st.caption(f"Confidence **{sel['confidence']:.0%}**")

            ctx = fetch_room_context(db, int(sel["geometry_id"]))
            when = sel["time"][:19].replace("T", " ")
            where_body = format_demo_where_body(ctx, int(sel["geometry_id"]))
            st.markdown(f"**Where:** {where_body}  \n**When:** {when}")
            if is_demo_unmapped_context(ctx):
                st.caption("Not linked to a named room on the floor plan — geometry ID is shown above.")

            st.markdown("**What happened**")
            st.write(sel["explanation"])

            st.info(f"**Recommended action:** {sel['recommended_action']}")

            st.markdown(
                '<span style="background:#1a5276;color:#fff;padding:4px 12px;border-radius:6px;'
                'font-size:13px;">Verified by Skeptic</span>',
                unsafe_allow_html=True,
            )
            st.caption(sel.get("skeptic_verification") or "Rule checks and cross-signals passed.")

            t_center = _parse_incident_time(sel["time"])
            gid = int(sel["geometry_id"])
            pm, pa = sel["primary_metric"], sel["primary_aggregation"]
            sup = sel.get("supporting_metric")
            em = _EXPLORER_METRIC_MAP.get(pm, "co2")
            if st.button("Jump to **Explore by floor** (preset metric & dates)", key="twin_jump_explorer"):
                st.session_state["explorer_metric"] = em
                st.session_state["explorer_start"] = (t_center - timedelta(days=5)).date()
                st.session_state["explorer_end"] = (t_center + timedelta(days=2)).date()
                st.success("Scroll to **Explore by floor** below — metric and date range are set.")

            try:
                primary_rows = fetch_metric_series(db, gid, pm, pa, t_center)
                sec_rows = fetch_supporting_series(db, gid, sup, "mean", t_center) if sup else []
                p_lab = f"{pm} ({pa})"
                s_lab = f"{sup} (mean)" if sup else ""
                fig = build_evidence_figure(
                    primary_rows,
                    sec_rows,
                    title=f"Evidence: {p_lab}" + (f" + {s_lab}" if s_lab else ""),
                    primary_label=p_lab,
                    secondary_label=s_lab,
                    incident_time=t_center,
                )
                st.plotly_chart(fig, use_container_width=True)
                st.markdown("**Hourly samples (excerpt)**")
                st.dataframe(
                    pd.DataFrame(evidence_table_rows(primary_rows)),
                    use_container_width=True,
                    hide_index=True,
                )
            except Exception as exc:
                st.warning("Could not load evidence chart.")
                st.caption(str(exc))

            with st.expander("Technical evidence JSON", expanded=False):
                st.json(sel.get("evidence", {}))

    with st.expander("Session alert history", expanded=False):
        hist = st.session_state.twin_alert_history
        if not hist:
            st.caption("No scans yet.")
        else:
            st.caption(f"{len(hist)} row(s) — each scan may add multiple incidents.")
            df_h = pd.DataFrame(hist)
            cols = [c for c in ["scanned_at", "severity", "confidence", "title", "room_name"] if c in df_h.columns]
            st.dataframe(df_h[cols] if cols else df_h, use_container_width=True, hide_index=True)

    st.markdown("---")


def init_runtime():
    db = DuckDBClient(
        db_path=":memory:",
        dataset_csv_path=str(DATASET_PATH),
        spaces_dim_csv_path=str(SPACES_DIM_PATH),
    )
    db.register_prepared_dataset()
    if SPACES_DIM_PATH.exists():
        db.register_spaces_dim()
    retrieval_agent = DataRetrievalAgent(db)
    insight_agent = VisualisationInsightAgent()
    chart_builder = ChartBuilder()
    return db, retrieval_agent, insight_agent, chart_builder


def to_dict(model_obj):
    return model_obj.model_dump() if hasattr(model_obj, "model_dump") else model_obj.dict()


def get_metric_counts(db):
    rows = db.query(
        """
        SELECT metric_name, COUNT(*) AS cnt
        FROM demo_metrics
        GROUP BY metric_name
        ORDER BY metric_name
        """
    )
    return {r["metric_name"]: int(r["cnt"]) for r in rows}


def render_results(intent, retrieval_result, insight_agent, chart_builder):
    """Show intent, SQL, table, chart, and summary. Stops early if no rows or chart fails."""
    st.divider()
    st.markdown("### Results")

    st.markdown("**Your question**")
    st.write(intent.user_question)

    if not retrieval_result.rows:
        st.warning(
            "No data matched this question. Try a different time range, metric, or space name. "
            "Supported metrics include occupancy, CO₂, temperature, humidity, and people count."
        )
        return

    chart_type = "bar" if intent.question_type == "ranking" else "line"
    summary = insight_agent.explain(intent, retrieval_result.rows, chart_type=chart_type)

    st.markdown("### Summary")
    st.info(summary)
    if getattr(insight_agent, "api_key", None):
        st.caption("Summary mode: LLM-enabled with automatic rule-based fallback.")
    else:
        st.caption("Summary mode: rule-based (set OPENAI_API_KEY to enable LLM summaries).")

    st.markdown("### Chart")
    try:
        if chart_type == "bar":
            fig = chart_builder.build_ranking_chart(retrieval_result.rows, title=intent.user_question)
        else:
            fig = chart_builder.build_trend_chart(retrieval_result.rows, title=intent.user_question)
    except Exception as exc:
        st.warning("The chart could not be built from this result.")
        st.caption(str(exc))
        return

    st.plotly_chart(fig, use_container_width=True)

    st.markdown("### Data")
    st.dataframe(retrieval_result.rows, use_container_width=True, hide_index=True)

    with st.expander("Technical details: parsed intent", expanded=False):
        st.json(to_dict(intent))
    with st.expander("Technical details: generated SQL", expanded=False):
        st.code(retrieval_result.sql, language="sql")
        st.caption(retrieval_result.note)


def render_space_explorer(db: DuckDBClient):
    """Building → floor → room treemap (mean metric by room for a selected period)."""
    st.divider()
    st.markdown("### Explore by floor")
    st.caption(
        "Interactive treemap: building → floor → room. "
        "Tile size and color reflect the mean value for the selected metric over the date range."
    )

    if not SPACES_DIM_PATH.exists():
        st.info(
            f"Space hierarchy file not found: `{SPACES_DIM_PATH}`. "
            "Run `python data_prep/build_spaces_dim.py` to generate it."
        )
        return

    col_m, col_d1, col_d2, col_adv = st.columns([1.2, 1, 1, 1.4])
    with col_m:
        explorer_metric = st.selectbox(
            "Metric",
            options=sorted(RETRIEVAL_ALLOWED_METRICS),
            index=sorted(RETRIEVAL_ALLOWED_METRICS).index("co2") if "co2" in RETRIEVAL_ALLOWED_METRICS else 0,
            key="explorer_metric",
        )
    with col_d1:
        start_d = st.date_input("Start date", value=date(2025, 3, 1), key="explorer_start")
    with col_d2:
        end_d = st.date_input("End date", value=date(2025, 6, 30), key="explorer_end")
    with col_adv:
        include_unmapped = st.checkbox(
            "Include unmapped spaces",
            value=False,
            help="Show geometries without hierarchy match (unmapped_space). Off by default.",
            key="explorer_include_unmapped",
        )

    if start_d > end_d:
        st.warning("Start date must be on or before end date.")
        return

    start_utc = datetime.combine(start_d, datetime.min.time()).replace(tzinfo=timezone.utc).isoformat()
    end_utc = (
        datetime.combine(end_d, datetime.max.time().replace(microsecond=0)).replace(tzinfo=timezone.utc).isoformat()
    )

    try:
        rows = fetch_room_mean_by_space(
            db,
            explorer_metric,
            start_utc,
            end_utc,
            include_unmapped=include_unmapped,
        )
    except Exception as exc:
        st.warning("Could not load treemap data.")
        st.caption(str(exc))
        return

    if not rows:
        st.info("No rows for this metric and date range (try widening the range or another metric).")
        return

    try:
        fig = build_space_treemap(
            rows,
            metric_label=explorer_metric,
            title=f"Mean {explorer_metric} by space ({start_d} → {end_d})",
        )
    except Exception as exc:
        st.warning("Could not build treemap.")
        st.caption(str(exc))
        return

    st.plotly_chart(fig, use_container_width=True)


def main():
    st.set_page_config(page_title="SmartViz Insight Assistant", layout="wide", initial_sidebar_state="collapsed")

    st.markdown("# SmartViz Insight Assistant")
    st.markdown(
        "**Twin Detective** scans live telemetry, applies rules, and surfaces verified incidents first. "
        "**Ask SmartViz** answers follow-up questions in plain language. "
        "**Explore by floor** shows how metrics vary across the building."
    )
    st.caption("Start with Twin Detective below, then ask a question or open the floor explorer.")

    if not DATASET_PATH.exists():
        st.error(
            f"Prepared dataset not found:\n\n`{DATASET_PATH}`\n\n"
            "Add `demo_metrics_filtered.csv` and `spaces_dim.csv` under **`./data/`** in this repo, "
            "or set **`SMARTVIZ_DATA_DIR`** to the folder that contains them, then reload. "
            "Run `python3 data_prep/prepare_dataset.py` after placing `data.csv` and `data2.csv` there."
        )
        st.stop()

    db, retrieval_agent, insight_agent, chart_builder = init_runtime()

    render_twin_detective(db)

    has_api_key = bool(os.getenv("OPENAI_API_KEY"))
    if not has_api_key:
        st.info(
            "Set `OPENAI_API_KEY` in your environment to use **Ask SmartViz**. "
            "**Explore by floor** works without it."
        )

    metric_counts = get_metric_counts(db)
    supported_metrics = sorted(RETRIEVAL_ALLOWED_METRICS)
    present_metrics = sorted(metric_counts.keys())
    missing_from_dataset = sorted(set(supported_metrics) - set(present_metrics))

    with st.expander("Runtime metric check", expanded=False):
        st.caption("Use this to confirm the currently running app path and loaded dataset.")
        st.write(f"Code-supported metrics: {', '.join(supported_metrics)}")
        st.write(f"Dataset-present metrics: {', '.join(present_metrics)}")
        st.write(
            "Missing from dataset: "
            + (", ".join(missing_from_dataset) if missing_from_dataset else "None")
        )
        st.json(metric_counts)

    st.markdown("---")
    st.markdown("### Ask a question")
    st.caption(
        "Examples: busiest room in April 2025 · room with highest CO₂ · hottest room · "
        "room with highest humidity · room with highest people count · "
        "occupancy trend for PES Founders Room over a short period. "
        "For one space, use the display name as in the data (e.g. **PES …**)."
    )

    input_col, button_col = st.columns([5, 1])
    with input_col:
        free_text = st.text_area(
            "Your question",
            height=100,
            placeholder=(
                "e.g. room with highest humidity · top 3 hottest rooms in April 2025 · "
                "people count trend for PES Rhodes Trust over a short period"
            ),
            key="free_text_question",
        )
    with button_col:
        st.write("")
        st.write("")
        ask_clicked = st.button("Ask SmartViz", type="primary", use_container_width=True)

    with st.expander("Example phrasing (copy or adapt)", expanded=False):
        st.markdown(
            "- busiest room in April 2025  \n"
            "- room with highest CO2  \n"
            "- hottest room in April 2025  \n"
            "- room with highest humidity  \n"
            "- top 5 rooms by average humidity in April 2025  \n"
            "- room with highest people count  \n"
            "- occupancy trend for PES Founders Room over a short period  \n\n"
            "*All examples go through the same LLM interpretation step.*"
        )

    if ask_clicked:
        if not has_api_key:
            st.error("**API key required** for natural-language questions. Set `OPENAI_API_KEY` and reload.")
        elif not free_text or not str(free_text).strip():
            st.warning("Please type a question, then click **Ask SmartViz**.")
        else:
            try:
                intent = QueryInterpretationAgent().parse_question(str(free_text).strip())
            except Exception as exc:
                st.error("We couldn’t interpret that question. Check your network and API key, then try again.")
                st.caption(str(exc))
            else:
                try:
                    retrieval_result = retrieval_agent.run(intent)
                except Exception as exc:
                    st.error("Something went wrong while fetching data.")
                    st.caption(str(exc))
                else:
                    render_results(intent, retrieval_result, insight_agent, chart_builder)

    render_space_explorer(db)


if __name__ == "__main__":
    main()
