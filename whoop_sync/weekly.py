"""Weekly job: read the raw tabs (read-only), compute stats for the most
recently completed ISO week, and upsert one row into weekly_summary.

Read-only enforcement: this module reaches the raw tabs only through
ReadOnlySheetClient.read_tab(); its write path asserts the target tab is
the summary tab and raises otherwise. That's the entire boundary -- one
guard, in one place, that's easy to audit.

No LLM call today (build_narrative is a stub returning ""); wiring one in
later means implementing that single function and does not touch daily.py.
Run: python -m whoop_sync.weekly
"""
from __future__ import annotations

import datetime as dt
import statistics
import sys
from typing import Any

from whoop_sync import config, schema
from whoop_sync.sheets import SheetClient


class ReadOnlyViolation(RuntimeError):
    pass


class ReadOnlySheetClient:
    """Wraps SheetClient so this job can only ever write to the summary tab."""

    def __init__(self, inner: SheetClient):
        self._inner = inner

    def read_tab(self, tab: str) -> list[list[Any]]:
        return self._inner.read_tab(tab)

    def ensure_summary_tab(self) -> None:
        self._inner.ensure_tab(config.TAB_SUMMARY, schema.SUMMARY_COLUMNS)

    def upsert_summary_row(self, row: list[Any]) -> tuple[int, int]:
        # No `tab` parameter exists on this method by design: it is the one
        # and only write path this job has, and it is hardwired to
        # config.TAB_SUMMARY so there is nothing for a caller to point
        # elsewhere. Any future write path added to this class must keep
        # that same property or explicitly justify why not.
        self._assert_summary_tab(config.TAB_SUMMARY)
        key_index = self._inner.read_key_column(config.TAB_SUMMARY)
        return self._inner.upsert_rows(config.TAB_SUMMARY, key_index, [row])

    @staticmethod
    def _assert_summary_tab(tab: str) -> None:
        if tab != config.TAB_SUMMARY:
            raise ReadOnlyViolation("weekly job may only write to the summary tab")


def _rows_to_dicts(rows: list[list[Any]], columns: tuple[str, ...]) -> list[dict[str, Any]]:
    if not rows:
        return []
    header, *data = rows
    out = []
    for r in data:
        padded = r + [""] * (len(columns) - len(r))
        out.append(dict(zip(columns, padded)))
    return out


def _to_float(value: Any) -> float | None:
    if value in ("", None):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _mean(values: list[float]) -> str:
    return round(statistics.mean(values), 2) if values else ""


def _iso_week_bounds(reference: dt.date) -> tuple[dt.date, dt.date]:
    """Most recently fully-completed ISO week (Mon-Sun) as of `reference`."""
    this_monday = reference - dt.timedelta(days=reference.weekday())
    last_monday = this_monday - dt.timedelta(days=7)
    last_sunday = last_monday + dt.timedelta(days=6)
    return last_monday, last_sunday


def _in_window(value: str, start: dt.date, end_exclusive: dt.date) -> bool:
    parsed = config.parse_iso_millis(value)
    if not parsed:
        return False
    d = parsed.date()
    return start <= d <= end_exclusive


def build_narrative(stats: dict[str, Any]) -> str:
    """Seam for the AI-generated narrative. Intentionally a stub for now --
    the user chose stats-only. Implement with a claude-opus-5 call here
    when ready; nothing else in this file or in daily.py needs to change.
    """
    return ""


def compute_week_stats(
    reader: ReadOnlySheetClient, week_start: dt.date, week_end: dt.date
) -> dict[str, Any]:
    recovery = _rows_to_dicts(reader.read_tab(config.TAB_RECOVERY), schema.RECOVERY_COLUMNS)
    sleep = _rows_to_dicts(reader.read_tab(config.TAB_SLEEP), schema.SLEEP_COLUMNS)
    workouts = _rows_to_dicts(reader.read_tab(config.TAB_WORKOUTS), schema.WORKOUT_COLUMNS)
    cycles = _rows_to_dicts(reader.read_tab(config.TAB_CYCLES), schema.CYCLE_COLUMNS)

    week_recovery = [r for r in recovery if _in_window(r["created_at"], week_start, week_end)]
    week_sleep = [r for r in sleep if _in_window(r["start"], week_start, week_end)]
    week_workouts = [w for w in workouts if _in_window(w["start"], week_start, week_end)]
    week_cycles = [c for c in cycles if _in_window(c["start"], week_start, week_end)]

    recovery_scores = [v for v in (_to_float(r["recovery_score"]) for r in week_recovery) if v is not None]
    hrv_values = [v for v in (_to_float(r["hrv_rmssd_milli"]) for r in week_recovery) if v is not None]
    rhr_values = [v for v in (_to_float(r["resting_heart_rate"]) for r in week_recovery) if v is not None]

    sleep_hours = [
        v / 3_600_000
        for v in (_to_float(r["total_in_bed_time_milli"]) for r in week_sleep)
        if v is not None
    ]
    sleep_perf = [v for v in (_to_float(r["sleep_performance_percentage"]) for r in week_sleep) if v is not None]
    sleep_debt_hours = [
        v / 3_600_000
        for v in (_to_float(r["need_from_sleep_debt_milli"]) for r in week_sleep)
        if v is not None
    ]

    strain_values = [v for v in (_to_float(c["strain"]) for c in week_cycles) if v is not None]
    workout_kj = [v for v in (_to_float(w["kilojoule"]) for w in week_workouts) if v is not None]

    stats: dict[str, Any] = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "generated_at": config.iso_millis(dt.datetime.now(dt.timezone.utc)),
        "days_with_recovery": len(week_recovery),
        "recovery_mean": _mean(recovery_scores),
        "recovery_min": round(min(recovery_scores), 2) if recovery_scores else "",
        "recovery_max": round(max(recovery_scores), 2) if recovery_scores else "",
        "hrv_mean": _mean(hrv_values),
        "rhr_mean": _mean(rhr_values),
        "sleep_hours_mean": _mean(sleep_hours),
        "sleep_performance_mean": _mean(sleep_perf),
        "sleep_debt_hours_mean": _mean(sleep_debt_hours),
        "strain_mean": _mean(strain_values),
        "strain_total": round(sum(strain_values), 2) if strain_values else "",
        "workout_count": len(week_workouts),
        "workout_kj_total": round(sum(workout_kj), 2) if workout_kj else "",
    }

    prior_start, prior_end = week_start - dt.timedelta(days=7), week_start - dt.timedelta(days=1)
    prior_recovery = [r for r in recovery if _in_window(r["created_at"], prior_start, prior_end)]
    prior_sleep = [r for r in sleep if _in_window(r["start"], prior_start, prior_end)]

    def _delta(cur: str, prior_values: list[float]) -> str:
        if cur == "" or not prior_values:
            return ""
        return round(cur - statistics.mean(prior_values), 2)

    prior_recovery_scores = [v for v in (_to_float(r["recovery_score"]) for r in prior_recovery) if v is not None]
    prior_hrv = [v for v in (_to_float(r["hrv_rmssd_milli"]) for r in prior_recovery) if v is not None]
    prior_sleep_hours = [
        v / 3_600_000
        for v in (_to_float(r["total_in_bed_time_milli"]) for r in prior_sleep)
        if v is not None
    ]

    stats["recovery_delta_vs_prior_week"] = _delta(stats["recovery_mean"], prior_recovery_scores)
    stats["hrv_delta_vs_prior_week"] = _delta(stats["hrv_mean"], prior_hrv)
    stats["sleep_hours_delta_vs_prior_week"] = _delta(stats["sleep_hours_mean"], prior_sleep_hours)
    stats["narrative"] = build_narrative(stats)

    return stats


def main() -> int:
    reader = ReadOnlySheetClient(SheetClient())
    reader.ensure_summary_tab()

    today = dt.datetime.now(dt.timezone.utc).date()
    week_start, week_end = _iso_week_bounds(today)

    stats = compute_week_stats(reader, week_start, week_end)
    row = [stats[col] for col in schema.SUMMARY_COLUMNS]

    n_appended, n_updated = reader.upsert_summary_row(row)
    print(
        f"[weekly_summary] week={stats['week_start']}..{stats['week_end']} "
        f"appended={n_appended} updated={n_updated} "
        f"recovery_mean={stats['recovery_mean']} strain_total={stats['strain_total']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
