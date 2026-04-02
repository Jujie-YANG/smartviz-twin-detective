#!/usr/bin/env bash
# Build demo_metrics_filtered.csv + spaces_dim.csv from data.csv + data2.csv in ./data (or SMARTVIZ_DATA_DIR).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${SMARTVIZ_DATA_DIR:-$ROOT/data}"

echo "Using data dir: $DATA_DIR"

python3 "$ROOT/data_prep/prepare_dataset.py" --data-dir "$DATA_DIR"
