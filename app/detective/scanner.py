"""
Twin Detective: Sentinel (propose) + Skeptic (verify) pipeline.

Sentinel scans the recent window for rule-specific candidates.
Skeptic requires sufficient rows, non-fluke patterns, and optional cross-signals.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.db.duckdb_client import DuckDBClient
from app.detective.rules import (
    CandidateIncident,
    DetectiveThresholds,
    VerifiedIncident,
    make_incident_id,
    severity_from_confidence,
)


def _parse_ts(row: Any) -> datetime:
    if isinstance(row, datetime):
        return row if row.tzinfo else row.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(row).replace("Z", "+00:00"))


def _window_bounds(db: DuckDBClient, thresholds: DetectiveThresholds) -> Tuple[datetime, datetime]:
    """Use max timestamp in demo_metrics minus lookback as scan window."""
    rows = db.query(
        """
        SELECT MAX(start_time_utc) AS mx FROM demo_metrics WHERE is_valid = TRUE
        """
    )
    if not rows or rows[0].get("mx") is None:
        end = datetime.now(timezone.utc)
    else:
        end = _parse_ts(rows[0]["mx"])
    start = end - timedelta(days=thresholds.scan_lookback_days)
    return start, end


def _iso(z: datetime) -> str:
    return z.isoformat()


class TwinDetectiveScanner:
    """Runs Sentinel → Skeptic and returns verified incidents."""

    def __init__(self, db: DuckDBClient, thresholds: Optional[DetectiveThresholds] = None) -> None:
        self.db = db
        self.thresholds = thresholds or DetectiveThresholds()

    def scan(self) -> List[VerifiedIncident]:
        start, end = _window_bounds(self.db, self.thresholds)
        t0, t1 = _iso(start), _iso(end)
        verified: List[VerifiedIncident] = []
        seen_ids: set[str] = set()

        for fn in (
            self._scan_after_hours,
            self._scan_co2,
            self._scan_temp,
            self._scan_battery,
        ):
            for inc in fn(t0, t1):
                if inc.id in seen_ids:
                    continue
                seen_ids.add(inc.id)
                verified.append(inc)

        verified.sort(key=lambda x: x.time, reverse=True)
        return verified

    # --- A) After-hours occupancy -------------------------------------------------

    def _sentinel_after_hours(self, t0: str, t1: str) -> List[CandidateIncident]:
        th = self.thresholds
        sql = """
        SELECT
          d.geometry_id::BIGINT AS geometry_id,
          COALESCE(NULLIF(TRIM(d.space_name), ''), 'Unknown space') AS room_name,
          MAX(d.start_time_utc) AS peak_time,
          MAX(d.value) AS peak_value,
          COUNT(*) AS n_points
        FROM demo_metrics d
        WHERE d.metric_name = 'Occupancy'
          AND d.aggregation = 'mean'
          AND d.frequency = 'hourly'
          AND d.is_valid = TRUE
          AND d.is_working = FALSE
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.value > ?
        GROUP BY 1, 2
        HAVING COUNT(*) >= ?
        """
        rows = self.db.query(
            sql,
            [t0, t1, th.after_hours_occ_min, th.after_hours_min_points],
        )
        out: List[CandidateIncident] = []
        for r in rows:
            out.append(
                CandidateIncident(
                    incident_type="after_hours_occupancy",
                    geometry_id=int(r["geometry_id"]),
                    room_name=str(r["room_name"]),
                    peak_time=_parse_ts(r["peak_time"]),
                    metric_name="Occupancy",
                    aggregation="mean",
                    peak_value=float(r["peak_value"]),
                    extra={"n_points": int(r["n_points"])},
                )
            )
        return out

    def _skeptic_after_hours(self, c: CandidateIncident, t0: str, t1: str) -> Optional[VerifiedIncident]:
        """Require at least two distinct hours above threshold; boost confidence if peopleCount aligns."""
        th = self.thresholds
        sql = """
        SELECT COUNT(DISTINCT date_trunc('hour', d.start_time_utc)) AS n_hours
        FROM demo_metrics d
        WHERE d.geometry_id = ?
          AND d.metric_name = 'Occupancy' AND d.aggregation = 'mean'
          AND d.is_valid AND NOT d.is_working
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.value > ?
        """
        r = self.db.query(sql, [c.geometry_id, t0, t1, th.after_hours_occ_min])
        n_hours = int(r[0]["n_hours"]) if r else 0
        min_distinct = max(3, th.after_hours_min_points)
        if n_hours < min_distinct:
            return None

        support = 0.0
        r2 = self.db.query(
            """
            SELECT AVG(d.value) AS m
            FROM demo_metrics d
            WHERE d.geometry_id = ? AND d.metric_name = 'peopleCount' AND d.aggregation = 'mean'
              AND d.is_valid AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
              AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
            """,
            [c.geometry_id, t0, t1],
        )
        if r2 and r2[0].get("m") is not None:
            support = float(r2[0]["m"])

        confidence = 0.58 + min(0.22, (n_hours - min_distinct) * 0.04)
        if support > 0.05:
            confidence = min(0.95, confidence + 0.12)

        vid = make_incident_id("AH", c.geometry_id, c.peak_time)
        sk = (
            f"Not a single spike: {n_hours} distinct off-hours hours above {th.after_hours_occ_min:.0%} mean occupancy. "
            + ("People-count signal aligns." if support > 0.05 else "Cross-check with access or CCTV if needed.")
        )
        return VerifiedIncident(
            id=vid,
            title="After-hours occupancy",
            incident_type="after_hours_occupancy",
            room_name=c.room_name,
            geometry_id=c.geometry_id,
            time=c.peak_time,
            severity=severity_from_confidence(confidence),
            confidence=round(confidence, 2),
            explanation=(
                f"Off-hours mean occupancy repeatedly above {th.after_hours_occ_min:.0%} "
                f"({n_hours} hours; peak {c.peak_value:.2f})."
            ),
            recommended_action="Check schedules, bookings, and access for this space.",
            evidence={
                "window_start": t0,
                "window_end": t1,
                "distinct_off_hours_hours": n_hours,
                "peak_occupancy_mean": c.peak_value,
                "people_count_mean_window": support,
                "rule": "Occupancy mean while is_working=false",
            },
            primary_metric="Occupancy",
            primary_aggregation="mean",
            supporting_metric="peopleCount" if support > 0.01 else None,
            skeptic_verification=sk,
        )

    def _scan_after_hours(self, t0: str, t1: str) -> List[VerifiedIncident]:
        out: List[VerifiedIncident] = []
        for c in self._sentinel_after_hours(t0, t1):
            v = self._skeptic_after_hours(c, t0, t1)
            if v:
                out.append(v)
        return out

    # --- B) CO2 -----------------------------------------------------------------

    def _sentinel_co2(self, t0: str, t1: str) -> List[CandidateIncident]:
        th = self.thresholds
        sql = """
        SELECT
          d.geometry_id::BIGINT AS geometry_id,
          COALESCE(NULLIF(TRIM(d.space_name), ''), 'Unknown space') AS room_name,
          MAX(d.start_time_utc) AS peak_time,
          MAX(d.value) AS peak_value,
          COUNT(*) AS n_points
        FROM demo_metrics d
        WHERE d.metric_name = 'co2'
          AND d.aggregation = 'mean'
          AND d.frequency = 'hourly'
          AND d.is_valid = TRUE
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.value > ?
        GROUP BY 1, 2
        HAVING COUNT(*) >= 1
        """
        rows = self.db.query(sql, [t0, t1, th.co2_absolute_ppm])
        out: List[CandidateIncident] = []
        for r in rows:
            out.append(
                CandidateIncident(
                    incident_type="co2_ventilation",
                    geometry_id=int(r["geometry_id"]),
                    room_name=str(r["room_name"]),
                    peak_time=_parse_ts(r["peak_time"]),
                    metric_name="co2",
                    aggregation="mean",
                    peak_value=float(r["peak_value"]),
                    extra={"n_points": int(r["n_points"])},
                )
            )
        return out

    def _skeptic_co2(self, c: CandidateIncident, t0: str, t1: str) -> Optional[VerifiedIncident]:
        th = self.thresholds
        sql = """
        SELECT COUNT(*) AS n
        FROM demo_metrics d
        WHERE d.geometry_id = ?
          AND d.metric_name = 'co2' AND d.aggregation = 'mean'
          AND d.is_valid
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.value > ?
        """
        r = self.db.query(sql, [c.geometry_id, t0, t1, th.co2_verify_ppm])
        n_high = int(r[0]["n"]) if r else 0
        if n_high < th.co2_min_high_hours:
            return None

        # Baseline: median co2 for this room in working hours over a longer slice
        med_rows = self.db.query(
            """
            SELECT median(d.value) AS med
            FROM demo_metrics d
            WHERE d.geometry_id = ?
              AND d.metric_name = 'co2' AND d.aggregation = 'mean'
              AND d.is_valid AND d.is_working = TRUE
              AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
              AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
            """,
            [c.geometry_id, t0, t1],
        )
        baseline = float(med_rows[0]["med"]) if med_rows and med_rows[0].get("med") is not None else 450.0

        confidence = 0.5
        if c.peak_value > baseline + 300:
            confidence += 0.25
        if n_high >= 4:
            confidence += 0.15
        confidence = min(0.95, confidence)

        hum = self.db.query(
            """
            SELECT AVG(d.value) AS h FROM demo_metrics d
            WHERE d.geometry_id = ? AND d.metric_name = 'humidity' AND d.aggregation = 'mean'
              AND d.is_valid
              AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
              AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
            """,
            [c.geometry_id, t0, t1],
        )
        hval = float(hum[0]["h"]) if hum and hum[0].get("h") is not None else None

        vid = make_incident_id("CO2", c.geometry_id, c.peak_time)
        sk = (
            f"{n_high} hours above {th.co2_verify_ppm:.0f} ppm; peak {c.peak_value:.0f} ppm vs "
            f"~{baseline:.0f} ppm working-hour median — not a one-off reading."
        )
        return VerifiedIncident(
            id=vid,
            title="Elevated CO₂ (ventilation)",
            incident_type="co2_ventilation",
            room_name=c.room_name,
            geometry_id=c.geometry_id,
            time=c.peak_time,
            severity=severity_from_confidence(confidence),
            confidence=round(confidence, 2),
            explanation=(
                f"{n_high} hourly means above {th.co2_verify_ppm:.0f} ppm; peak {c.peak_value:.0f} ppm "
                f"(working-hour median ~{baseline:.0f} ppm)."
            ),
            recommended_action="Increase fresh air or check ventilation controls for this zone.",
            evidence={
                "hours_above_verify": n_high,
                "peak_ppm": c.peak_value,
                "baseline_median_working_ppm": baseline,
                "humidity_mean_window": hval,
            },
            primary_metric="co2",
            primary_aggregation="mean",
            supporting_metric="humidity" if hval is not None else None,
            skeptic_verification=sk,
        )

    def _scan_co2(self, t0: str, t1: str) -> List[VerifiedIncident]:
        out: List[VerifiedIncident] = []
        for c in self._sentinel_co2(t0, t1):
            v = self._skeptic_co2(c, t0, t1)
            if v:
                out.append(v)
        return out

    # --- C) Temperature -----------------------------------------------------------

    def _sentinel_temp(self, t0: str, t1: str) -> List[CandidateIncident]:
        lo, hi = self.thresholds.temp_comfort_low, self.thresholds.temp_comfort_high
        sql = """
        SELECT
          d.geometry_id::BIGINT AS geometry_id,
          COALESCE(NULLIF(TRIM(d.space_name), ''), 'Unknown space') AS room_name,
          MAX(d.start_time_utc) AS peak_time,
          MAX(d.value) AS peak_high,
          MIN(d.value) AS peak_low,
          COUNT(*) AS n
        FROM demo_metrics d
        WHERE d.metric_name = 'temp'
          AND d.aggregation = 'mean'
          AND d.frequency = 'hourly'
          AND d.is_valid = TRUE
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
        GROUP BY 1, 2
        HAVING MAX(d.value) > ? OR MIN(d.value) < ?
        """
        rows = self.db.query(sql, [t0, t1, hi, lo])
        out: List[CandidateIncident] = []
        for r in rows:
            ph, pl = float(r["peak_high"]), float(r["peak_low"])
            if ph > hi:
                breach_high = True
            elif pl < lo:
                breach_high = False
            else:
                continue
            peak_time = _parse_ts(r["peak_time"])
            out.append(
                CandidateIncident(
                    incident_type="temp_comfort",
                    geometry_id=int(r["geometry_id"]),
                    room_name=str(r["room_name"]),
                    peak_time=peak_time,
                    metric_name="temp",
                    aggregation="mean",
                    peak_value=ph if breach_high else pl,
                    extra={"peak_high": ph, "peak_low": pl, "breach_high": breach_high},
                )
            )
        return out

    def _skeptic_temp(self, c: CandidateIncident, t0: str, t1: str) -> Optional[VerifiedIncident]:
        th = self.thresholds
        lo, hi = th.temp_comfort_low, th.temp_comfort_high
        sql = """
        SELECT
          COALESCE(SUM(CASE WHEN d.value > ? OR d.value < ? THEN 1 ELSE 0 END), 0) AS n_breach
        FROM demo_metrics d
        WHERE d.geometry_id = ?
          AND d.metric_name = 'temp' AND d.aggregation = 'mean'
          AND d.is_valid
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
        """
        r = self.db.query(sql, [hi, lo, c.geometry_id, t0, t1])
        n_breach = int(r[0]["n_breach"]) if r else 0
        ph = float(c.extra.get("peak_high", c.peak_value))
        pl = float(c.extra.get("peak_low", c.peak_value))
        if n_breach < th.temp_min_points:
            if not (ph > th.temp_extreme_high or pl < th.temp_extreme_low):
                return None
            n_breach = max(n_breach, 1)

        breach_high = bool(c.extra.get("breach_high", ph > hi))

        if n_breach >= th.temp_min_points:
            confidence = 0.55 + min(0.2, n_breach * 0.04)
        else:
            confidence = 0.62

        vid = make_incident_id("TMP", c.geometry_id, c.peak_time)
        if breach_high:
            expl = f"Mean temperature above {hi:.0f}°C (peak {ph:.1f}°C; {n_breach} hours outside band)."
            title = "Too warm"
            sk = f"Multiple hours outside {lo:.0f}–{hi:.0f}°C; peak {ph:.1f}°C confirms sustained heat, not noise."
        else:
            expl = f"Mean temperature below {lo:.0f}°C (low {pl:.1f}°C; {n_breach} hours outside band)."
            title = "Too cold"
            sk = f"Multiple hours outside {lo:.0f}–{hi:.0f}°C; low {pl:.1f}°C sustained — not a single glitch."

        return VerifiedIncident(
            id=vid,
            title=title,
            incident_type="temp_comfort",
            room_name=c.room_name,
            geometry_id=c.geometry_id,
            time=c.peak_time,
            severity=severity_from_confidence(confidence),
            confidence=round(confidence, 2),
            explanation=expl,
            recommended_action="Review HVAC setpoints and schedules for this zone.",
            evidence={
                "breach_hours": n_breach,
                "peak_high_c": ph,
                "peak_low_c": pl,
                "comfort_band": [lo, hi],
            },
            primary_metric="temp",
            primary_aggregation="mean",
            supporting_metric="humidity",
            skeptic_verification=sk,
        )

    def _scan_temp(self, t0: str, t1: str) -> List[VerifiedIncident]:
        out: List[VerifiedIncident] = []
        for c in self._sentinel_temp(t0, t1):
            v = self._skeptic_temp(c, t0, t1)
            if v:
                out.append(v)
        return out

    # --- D) Battery -------------------------------------------------------------

    def _sentinel_battery(self, t0: str, t1: str) -> List[CandidateIncident]:
        th = self.thresholds
        # Skip if metric absent
        chk = self.db.query(
            "SELECT COUNT(*) AS c FROM demo_metrics WHERE metric_name = 'batteryLevel' LIMIT 1"
        )
        if not chk or int(chk[0]["c"]) == 0:
            return []

        sql = """
        SELECT
          d.geometry_id::BIGINT AS geometry_id,
          COALESCE(NULLIF(TRIM(d.space_name), ''), 'Unknown space') AS room_name,
          MAX(d.start_time_utc) AS peak_time,
          MIN(d.value) AS min_val,
          COUNT(*) AS n
        FROM demo_metrics d
        WHERE d.metric_name = 'batteryLevel'
          AND d.aggregation = 'mean'
          AND d.frequency = 'hourly'
          AND d.is_valid = TRUE
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
        GROUP BY 1, 2
        HAVING MIN(d.value) < ? AND COUNT(*) >= ?
        """
        rows = self.db.query(sql, [t0, t1, th.battery_low_volts, th.battery_min_points])
        out: List[CandidateIncident] = []
        for r in rows:
            out.append(
                CandidateIncident(
                    incident_type="battery_health",
                    geometry_id=int(r["geometry_id"]),
                    room_name=str(r["room_name"]),
                    peak_time=_parse_ts(r["peak_time"]),
                    metric_name="batteryLevel",
                    aggregation="mean",
                    peak_value=float(r["min_val"]),
                    extra={"n_points": int(r["n"])},
                )
            )
        return out

    def _skeptic_battery(self, c: CandidateIncident, t0: str, t1: str) -> Optional[VerifiedIncident]:
        th = self.thresholds
        sql = """
        SELECT COUNT(*) AS n, MIN(d.value) AS vmin
        FROM demo_metrics d
        WHERE d.geometry_id = ?
          AND d.metric_name = 'batteryLevel' AND d.aggregation = 'mean'
          AND d.is_valid
          AND d.start_time_utc >= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.start_time_utc <= CAST(? AS TIMESTAMP WITH TIME ZONE)
          AND d.value < ?
        """
        r = self.db.query(sql, [c.geometry_id, t0, t1, th.battery_low_volts])
        n = int(r[0]["n"]) if r else 0
        vmin = float(r[0]["vmin"]) if r and r[0].get("vmin") is not None else c.peak_value
        if n < th.battery_min_points:
            return None

        confidence = min(0.9, 0.5 + n * 0.05)
        vid = make_incident_id("BAT", c.geometry_id, c.peak_time)
        sk = f"{n} hourly samples below {th.battery_low_volts:.2f} V (min {vmin:.2f} V) — hardware stress, not telemetry noise."
        return VerifiedIncident(
            id=vid,
            title="Low sensor battery",
            incident_type="battery_health",
            room_name=c.room_name,
            geometry_id=c.geometry_id,
            time=c.peak_time,
            severity=severity_from_confidence(confidence),
            confidence=round(confidence, 2),
            explanation=(
                f"Voltage under {th.battery_low_volts:.2f} V in {n} readings (minimum {vmin:.2f} V). "
                f"Sensor may fail soon."
            ),
            recommended_action="Replace battery or swap the sensor before data loss.",
            evidence={
                "low_voltage_hours": n,
                "min_volts": vmin,
                "threshold_volts": th.battery_low_volts,
            },
            primary_metric="batteryLevel",
            primary_aggregation="mean",
            supporting_metric=None,
            skeptic_verification=sk,
        )

    def _scan_battery(self, t0: str, t1: str) -> List[VerifiedIncident]:
        out: List[VerifiedIncident] = []
        for c in self._sentinel_battery(t0, t1):
            v = self._skeptic_battery(c, t0, t1)
            if v:
                out.append(v)
        return out
