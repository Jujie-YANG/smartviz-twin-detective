#!/usr/bin/env python3
"""Build demo_metrics_filtered.csv and spaces_dim.csv from raw telemetry + hierarchy CSVs."""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_DATA = ROOT / "data"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build demo_metrics_filtered.csv + spaces_dim.csv from data.csv + data2.csv."
    )
    parser.add_argument(
        "--data-dir",
        default=str(_DEFAULT_DATA),
        help="Folder containing data.csv, data2.csv (default: <repo>/data)",
    )
    args = parser.parse_args()
    data_dir = Path(args.data_dir)

    cmds = [
        [
            sys.executable,
            str(ROOT / "data_prep" / "prepare_demo_dataset.py"),
            "--hierarchy",
            str(data_dir / "data.csv"),
            "--timeaggregated",
            str(data_dir / "data2.csv"),
            "--output-csv",
            str(data_dir / "demo_metrics_filtered.csv"),
            "--output-report",
            str(data_dir / "prepare_report.json"),
            "--start-date",
            "2025-03-01",
            "--end-date",
            "2025-07-09",
            "--metrics",
            "Occupancy",
            "co2",
            "temp",
            "humidity",
            "peopleCount",
            "batteryLevel",
            "--allow-unmatched-metrics",
            "peopleCount",
            "batteryLevel",
        ],
        [
            sys.executable,
            str(ROOT / "data_prep" / "build_spaces_dim.py"),
            "--hierarchy",
            str(data_dir / "data.csv"),
            "--prepared-metrics",
            str(data_dir / "demo_metrics_filtered.csv"),
            "--output-csv",
            str(data_dir / "spaces_dim.csv"),
        ],
    ]
    for c in cmds:
        subprocess.check_call(c)
    print(f"Wrote {data_dir / 'demo_metrics_filtered.csv'} and {data_dir / 'spaces_dim.csv'}")


if __name__ == "__main__":
    main()
