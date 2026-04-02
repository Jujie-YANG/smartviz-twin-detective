"""
Rule definitions and Sentinel candidate extraction for Twin Detective.

All logic is transparent SQL + thresholds — no ML.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

# --- Tunable thresholds (practical defaults for demo data) ---------------------------------

@dataclass
class DetectiveThresholds:
    """Central place to tune detection; exposed in UI via session overrides later."""

    # A) After-hours occupancy (mean hourly Occupancy when is_working is false)
    after_hours_occ_min: float = 0.18
    after_hours_min_points: int = 3  # Sentinel: qualifying hourly rows; Skeptic uses max(3, this) distinct hours

    # B) CO2 ventilation stress (ppm, mean hourly)
    co2_absolute_ppm: float = 1150.0
    co2_verify_ppm: float = 950.0
    co2_baseline_window_days: int = 14  # for "above baseline" helper (optional)
    co2_min_high_hours: int = 3  # Skeptic: sustained hours above verify threshold

    # C) Temperature comfort (°C, mean hourly)
    temp_comfort_low: float = 18.0
    temp_comfort_high: float = 26.0
    temp_extreme_low: float = 15.5
    temp_extreme_high: float = 28.5
    temp_min_points: int = 3

    # D) Battery (volts on this dataset — typical range ~2.4–3.8 V)
    battery_low_volts: float = 2.52
    battery_min_points: int = 4

    # Sentinel window: last N days of data ending at dataset max time
    scan_lookback_days: int = 10


@dataclass
class CandidateIncident:
    """Raw row from Sentinel before Skeptic verification."""

    incident_type: str
    geometry_id: int
    room_name: str
    peak_time: datetime
    metric_name: str
    aggregation: str
    peak_value: float
    support_value: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class VerifiedIncident:
    """Surfaced to the UI after Skeptic approval."""

    id: str
    title: str
    incident_type: str
    room_name: str
    geometry_id: int
    time: datetime
    severity: str  # "low" | "medium" | "high"
    confidence: float  # 0..1
    explanation: str
    recommended_action: str
    evidence: Dict[str, Any]
    primary_metric: str
    primary_aggregation: str
    supporting_metric: Optional[str] = None
    skeptic_verification: str = ""


def severity_from_confidence(c: float) -> str:
    if c >= 0.72:
        return "high"
    if c >= 0.48:
        return "medium"
    return "low"


def make_incident_id(incident_type: str, geometry_id: int, t: datetime) -> str:
    ts = t.strftime("%Y%m%d%H%M")
    return f"{incident_type}-{geometry_id}-{ts}"
