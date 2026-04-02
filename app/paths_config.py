"""
Resolve paths to prepared CSVs.

Search order (first pair of ``demo_metrics_filtered.csv`` + ``spaces_dim.csv`` wins):

1. ``SMARTVIZ_DATA_DIR`` or ``SMARTVIZ_HACKATHON_DIR`` — folder with generated files
   (and optionally ``data.csv``, ``data1.csv``, ``data2.csv`` sources for prep scripts).
2. ``<repo_root>/data`` — recommended: put sources + generated CSVs here.
3. ``<repo_root>/data_prep/output`` — alternate build output from data prep.

No machine-specific paths are hardcoded.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Tuple


def _exists_pair(dataset: Path, spaces: Path) -> bool:
    return dataset.is_file() and spaces.is_file()


def resolve_prepared_csv_paths(repo_root: Path) -> Tuple[Path, Path]:
    repo_root = repo_root.resolve()
    candidates: list[Path] = []
    for env_key in ("SMARTVIZ_DATA_DIR", "SMARTVIZ_HACKATHON_DIR"):
        raw = os.getenv(env_key, "").strip()
        if raw:
            candidates.append(Path(raw).expanduser().resolve())
    candidates.append(repo_root / "data")
    candidates.append(repo_root / "data_prep" / "output")

    for base in candidates:
        ds = base / "demo_metrics_filtered.csv"
        sp = base / "spaces_dim.csv"
        if _exists_pair(ds, sp):
            return ds, sp

    return (
        repo_root / "data_prep" / "output" / "demo_metrics_filtered.csv",
        repo_root / "data_prep" / "output" / "spaces_dim.csv",
    )
