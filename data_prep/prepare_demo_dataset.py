#!/usr/bin/env python3
import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_METRICS = ["Occupancy", "co2", "temp", "humidity", "peopleCount"]
DEFAULT_START_DATE = "2025-03-01"
DEFAULT_END_DATE = "2025-06-30"


def parse_datetime(value: str):
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f %z", "%Y-%m-%d %H:%M:%S %z"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_bool(value: str):
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"true", "t", "1"}:
        return True
    if normalized in {"false", "f", "0"}:
        return False
    return None


def load_hierarchy(hierarchy_csv: Path):
    geometry_lookup = {}
    with hierarchy_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            geometry_id = (row.get("geometry_id") or "").strip()
            if not geometry_id:
                continue
            geometry_lookup[geometry_id] = {
                "space_name": (row.get("display_name") or "").strip(),
                "space_slug": (row.get("name") or "").strip(),
                "hierarchy_type": (row.get("hierarchy_type") or "").strip(),
                "parent_name": (row.get("parent") or "").strip(),
                "portfolio_name": (row.get("portfolio_name") or "").strip(),
                "portfolio_id_hierarchy": (row.get("portfolio_id") or "").strip(),
            }
    return geometry_lookup


def main():
    parser = argparse.ArgumentParser(description="Prepare dissertation demo dataset.")
    parser.add_argument("--hierarchy", required=True, help="Hierarchy CSV path")
    parser.add_argument("--timeaggregated", required=True, help="Large cleaned timeaggregated CSV path")
    parser.add_argument("--output-csv", required=True, help="Output filtered CSV path")
    parser.add_argument("--output-report", required=True, help="Output JSON quality report path")
    parser.add_argument("--metrics", nargs="+", default=DEFAULT_METRICS, help="Metric names to keep")
    parser.add_argument(
        "--allow-unmatched-metrics",
        nargs="*",
        default=["peopleCount"],
        help="Metrics allowed to pass even when geometry has no hierarchy match",
    )
    parser.add_argument("--frequency", default="hourly", help="Frequency filter, default hourly")
    parser.add_argument("--start-date", default=DEFAULT_START_DATE, help="YYYY-MM-DD inclusive")
    parser.add_argument("--end-date", default=DEFAULT_END_DATE, help="YYYY-MM-DD inclusive")
    parser.add_argument(
        "--require-hierarchy-match",
        action="store_true",
        help="Drop rows whose geometry_id does not exist in hierarchy",
    )
    args = parser.parse_args()

    metrics = list(dict.fromkeys(args.metrics))
    allowed_metrics = set(metrics)
    allow_unmatched_metrics = set(args.allow_unmatched_metrics or [])

    start_bound = datetime.strptime(args.start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_bound = datetime.strptime(args.end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_bound = end_bound.replace(hour=23, minute=59, second=59)

    hierarchy_lookup = load_hierarchy(Path(args.hierarchy))
    hierarchy_geometry_ids = set(hierarchy_lookup.keys())

    output_path = Path(args.output_csv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path = Path(args.output_report)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    output_columns = [
        "frequency",
        "start_time_utc",
        "end_time_utc",
        "metric_name",
        "aggregation",
        "value",
        "geometry_id",
        "is_holiday",
        "is_valid",
        "is_working",
        "portfolio_id",
        "data_source_id",
        "space_name",
        "space_slug",
        "hierarchy_type",
        "parent_name",
        "portfolio_name",
    ]

    stats = {
        "input_rows": 0,
        "output_rows": 0,
        "rejected_metric": 0,
        "rejected_frequency": 0,
        "rejected_invalid_timestamp": 0,
        "rejected_outside_date_range": 0,
        "rejected_missing_value": 0,
        "rejected_missing_geometry_id": 0,
        "rejected_hierarchy_mismatch": 0,
        "kept_unmatched_hierarchy": 0,
        "duplicates_removed": 0,
        "unmatched_geometry_ids_sample": [],
        "metrics_kept": sorted(allowed_metrics),
    }

    metric_row_counts = defaultdict(int)
    metric_geometry_counts = defaultdict(set)
    duplicate_keys = set()
    unmatched_geometry_ids = set()

    with Path(args.timeaggregated).open("r", encoding="utf-8", newline="") as source_fh, output_path.open(
        "w", encoding="utf-8", newline=""
    ) as out_fh:
        reader = csv.DictReader(source_fh)
        writer = csv.DictWriter(out_fh, fieldnames=output_columns)
        writer.writeheader()

        for row in reader:
            stats["input_rows"] += 1

            metric_name = (row.get("metric_name") or "").strip()
            if metric_name not in allowed_metrics:
                stats["rejected_metric"] += 1
                continue

            frequency = (row.get("frequency") or "").strip()
            if frequency != args.frequency:
                stats["rejected_frequency"] += 1
                continue

            start_time = parse_datetime(row.get("start_time"))
            end_time = parse_datetime(row.get("end_time"))
            if start_time is None or end_time is None or end_time < start_time:
                stats["rejected_invalid_timestamp"] += 1
                continue

            start_utc = start_time.astimezone(timezone.utc)
            end_utc = end_time.astimezone(timezone.utc)
            if start_utc < start_bound or start_utc > end_bound:
                stats["rejected_outside_date_range"] += 1
                continue

            geometry_id = (row.get("geometry_id") or "").strip()
            if not geometry_id:
                stats["rejected_missing_geometry_id"] += 1
                continue

            hierarchy_row = hierarchy_lookup.get(geometry_id)
            if hierarchy_row is None:
                unmatched_geometry_ids.add(geometry_id)
                if args.require_hierarchy_match and metric_name not in allow_unmatched_metrics:
                    stats["rejected_hierarchy_mismatch"] += 1
                    continue
                if metric_name in allow_unmatched_metrics:
                    stats["kept_unmatched_hierarchy"] += 1
                hierarchy_row = {
                    "space_name": f"Unmapped Space {geometry_id}",
                    "space_slug": f"unmapped-{geometry_id}",
                    "hierarchy_type": "unmapped_space",
                    "parent_name": "unmapped",
                    "portfolio_name": "unmapped",
                    "portfolio_id_hierarchy": "",
                }

            value_raw = (row.get("value") or "").strip()
            try:
                value = float(value_raw)
            except ValueError:
                stats["rejected_missing_value"] += 1
                continue

            aggregation = (row.get("aggregation") or "").strip()
            business_key = (metric_name, frequency, start_utc.isoformat(), end_utc.isoformat(), aggregation, geometry_id)
            if business_key in duplicate_keys:
                stats["duplicates_removed"] += 1
                continue
            duplicate_keys.add(business_key)

            output_row = {
                "frequency": frequency,
                "start_time_utc": start_utc.isoformat(),
                "end_time_utc": end_utc.isoformat(),
                "metric_name": metric_name,
                "aggregation": aggregation,
                "value": value,
                "geometry_id": geometry_id,
                "is_holiday": parse_bool(row.get("is_holiday")),
                "is_valid": parse_bool(row.get("is_valid")),
                "is_working": parse_bool(row.get("is_working")),
                "portfolio_id": (row.get("portfolio_id") or "").strip(),
                "data_source_id": (row.get("data_source_id") or "").strip(),
                "space_name": hierarchy_row["space_name"],
                "space_slug": hierarchy_row["space_slug"],
                "hierarchy_type": hierarchy_row["hierarchy_type"],
                "parent_name": hierarchy_row["parent_name"],
                "portfolio_name": hierarchy_row["portfolio_name"],
            }
            writer.writerow(output_row)

            stats["output_rows"] += 1
            metric_row_counts[metric_name] += 1
            metric_geometry_counts[metric_name].add(geometry_id)

    stats["unmatched_geometry_ids_sample"] = sorted(unmatched_geometry_ids)[:20]
    stats["distinct_geometry_ids_in_hierarchy"] = len(hierarchy_geometry_ids)
    stats["distinct_geometry_ids_unmatched"] = len(unmatched_geometry_ids)
    stats["metric_row_counts"] = dict(sorted(metric_row_counts.items()))
    stats["metric_distinct_geometry_counts"] = {
        metric: len(geos) for metric, geos in sorted(metric_geometry_counts.items())
    }

    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=2)

    print(f"Wrote filtered dataset: {output_path}")
    print(f"Wrote quality report: {report_path}")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
