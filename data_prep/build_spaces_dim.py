#!/usr/bin/env python3
"""Build spaces_dim.csv from hierarchy CSV and optional prepared metrics CSV."""

import argparse
import csv
import re
from pathlib import Path


FLOOR_PATTERN = re.compile(r"floor-(\d+)", re.IGNORECASE)


def parse_floor_label(space_slug: str) -> str:
    """Derive a display floor label from slug/name, e.g. sbs-floor-0-cafe -> Floor 0."""
    if not space_slug:
        return ""
    m = FLOOR_PATTERN.search(space_slug.strip())
    if m:
        return f"Floor {m.group(1)}"
    return ""


def main():
    parser = argparse.ArgumentParser(description="Build spaces dimension table for treemap / joins.")
    parser.add_argument("--hierarchy", required=True, help="Hierarchy CSV path")
    parser.add_argument(
        "--prepared-metrics",
        default="",
        help="Optional prepared demo_metrics CSV to add unmapped geometry rows",
    )
    parser.add_argument("--output-csv", required=True, help="Output spaces_dim.csv path")
    args = parser.parse_args()

    hierarchy_path = Path(args.hierarchy)
    out_path = Path(args.output_csv)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    building_display = "PES"
    rows_by_geometry: dict[str, dict] = {}

    with hierarchy_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            gid = (row.get("geometry_id") or "").strip()
            if not gid:
                continue
            name = (row.get("name") or "").strip()
            display = (row.get("display_name") or "").strip()
            parent = (row.get("parent") or "").strip()
            htype = (row.get("hierarchy_type") or "").strip()
            portfolio = (row.get("portfolio_name") or "").strip()

            if name == "sbs" and display:
                building_display = display

            floor_label = parse_floor_label(name)
            if name == "sbs":
                floor_label = ""

            building = building_display if parent == "sbs" or name == "sbs" else (display if not parent else building_display)

            rows_by_geometry[gid] = {
                "geometry_id": gid,
                "space_name": display,
                "space_slug": name,
                "parent_name": parent,
                "hierarchy_type": htype,
                "is_mapped_to_hierarchy": "true",
                "floor": floor_label,
                "building": building if name != "sbs" else building_display,
                "portfolio_name": portfolio,
            }

    prepared_path = Path(args.prepared_metrics) if args.prepared_metrics else None
    if prepared_path and prepared_path.exists():
        seen_unmapped = set()
        with prepared_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if (row.get("hierarchy_type") or "").strip() != "unmapped_space":
                    continue
                gid = (row.get("geometry_id") or "").strip()
                if not gid or gid in rows_by_geometry or gid in seen_unmapped:
                    continue
                seen_unmapped.add(gid)
                rows_by_geometry[gid] = {
                    "geometry_id": gid,
                    "space_name": (row.get("space_name") or "").strip(),
                    "space_slug": (row.get("space_slug") or "").strip(),
                    "parent_name": (row.get("parent_name") or "").strip(),
                    "hierarchy_type": "unmapped_space",
                    "is_mapped_to_hierarchy": "false",
                    "floor": "",
                    "building": "Unmapped",
                    "portfolio_name": (row.get("portfolio_name") or "").strip(),
                }

    fieldnames = [
        "geometry_id",
        "space_name",
        "space_slug",
        "parent_name",
        "hierarchy_type",
        "is_mapped_to_hierarchy",
        "floor",
        "building",
        "portfolio_name",
    ]

    with out_path.open("w", encoding="utf-8", newline="") as out_fh:
        writer = csv.DictWriter(out_fh, fieldnames=fieldnames)
        writer.writeheader()
        for gid in sorted(rows_by_geometry.keys(), key=lambda x: int(x) if x.isdigit() else x):
            writer.writerow(rows_by_geometry[gid])

    print(f"Wrote {len(rows_by_geometry)} rows to {out_path}")


if __name__ == "__main__":
    main()
