"""
Filter and rank verified incidents for demo: less noise, clearer signal.

De-duplicates same room + incident type within a time window (keeps strongest).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Callable, List, Optional, Tuple

from app.detective.rules import VerifiedIncident

# Severity sort weight (higher = show first)
_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}


def _strength_key(inc: VerifiedIncident) -> Tuple[int, float]:
    return (_SEVERITY_RANK.get(inc.severity, 0), inc.confidence)


def sort_by_strength(incidents: List[VerifiedIncident]) -> List[VerifiedIncident]:
    """Sort by severity (high first), then confidence (desc)."""
    return sorted(incidents, key=_strength_key, reverse=True)


def dedupe_same_room_and_type(
    incidents: List[VerifiedIncident],
    *,
    window_hours: float = 72.0,
) -> List[VerifiedIncident]:
    """
    For the same geometry_id + incident_type, keep only one incident per
    sliding window, retaining the strongest by (severity, confidence).
    Process strongest-first so weaker duplicates drop away.
    """
    ordered = sort_by_strength(incidents)
    kept: List[VerifiedIncident] = []
    window = timedelta(hours=window_hours)
    for inc in ordered:
        drop = False
        for k in kept:
            if k.geometry_id != inc.geometry_id or k.incident_type != inc.incident_type:
                continue
            if abs(inc.time - k.time) <= window:
                drop = True
                break
        if not drop:
            kept.append(inc)
    # Re-sort for stable display (severity, confidence, time)
    return sorted(kept, key=lambda x: (_strength_key(x), x.time.timestamp()), reverse=True)


def prepare_for_demo(
    incidents: List[VerifiedIncident],
    *,
    top_n: int = 5,
    dedupe_window_hours: float = 72.0,
    prefer_mapped_geometry: bool = False,
    geometry_is_mapped: Optional[Callable[[int], bool]] = None,
) -> Tuple[List[VerifiedIncident], List[VerifiedIncident]]:
    """
    Returns (top_live_incidents, all_deduped_sorted).

    Full list is the de-duplicated set; live is the first ``top_n`` strongest.
    If ``prefer_mapped_geometry`` and ``geometry_is_mapped`` are set, mapped
    geometries are ordered before unmapped when choosing the top_n slice only.
    """
    full = dedupe_same_room_and_type(incidents, window_hours=dedupe_window_hours)
    full = sort_by_strength(full)
    if prefer_mapped_geometry and geometry_is_mapped is not None:
        mapped = [x for x in full if geometry_is_mapped(x.geometry_id)]
        unmapped = [x for x in full if not geometry_is_mapped(x.geometry_id)]
        merged = mapped + unmapped
        live = merged[:top_n]
    else:
        live = full[:top_n]
    return live, full
