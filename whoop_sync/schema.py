"""Per-resource column layout and record -> row flattening.

Column A of every raw tab is the natural dedup key, column B is always
`updated_at`. Field access uses .get() chains throughout because a record
whose score_state isn't SCORED has no `score` object at all (WHOOP omits it
entirely rather than sending nulls), and an in-progress cycle has `end: null`.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, NamedTuple

import whoop_sync.config as config


class Resource(NamedTuple):
    tab: str
    key_field: str  # top-level field on the raw record used as the dedup key
    columns: tuple[str, ...]  # sheet header row, columns[0] is the key, columns[1] is updated_at
    flatten: Callable[[dict[str, Any]], list[Any]]


def _g(d: dict | None, *path, default=""):
    """Safe nested get: _g(record, 'score', 'recovery_score')."""
    cur = d
    for p in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
    return default if cur is None else cur


def _bool_str(v) -> str:
    if v is True:
        return "TRUE"
    if v is False:
        return "FALSE"
    return ""


def _ms_to_hours(ms) -> Any:
    """Millisecond duration -> decimal hours, 2 dp. '' passes through unchanged
    (e.g. a PENDING_SCORE record whose score object -- and so its ms field --
    doesn't exist, per _g's default)."""
    if ms == "" or ms is None:
        return ""
    try:
        return round(float(ms) / 3_600_000, 2)
    except (TypeError, ValueError):
        return ""


def _ms_to_minutes(ms) -> Any:
    """Millisecond duration -> decimal minutes, 1 dp."""
    if ms == "" or ms is None:
        return ""
    try:
        return round(float(ms) / 60_000, 1)
    except (TypeError, ValueError):
        return ""


def _m_to_km(meters) -> Any:
    """Meters -> kilometers, 2 dp."""
    if meters == "" or meters is None:
        return ""
    try:
        return round(float(meters) / 1000, 2)
    except (TypeError, ValueError):
        return ""


def _kj_to_kcal(kj) -> Any:
    """Kilojoules -> kilocalories, rounded to the nearest whole number --
    matches how fitness apps (including Whoop itself) usually display energy.
    """
    if kj == "" or kj is None:
        return ""
    try:
        return round(float(kj) / 4.184)
    except (TypeError, ValueError):
        return ""


def _local_str(iso_utc: str, offset: str) -> str:
    """Combine a raw UTC timestamp with a Whoop `timezone_offset` string
    (e.g. "-04:00") into a readable local "YYYY-MM-DD HH:MM". Returns ''
    if either input is missing or unparseable -- e.g. an in-progress cycle's
    blank `end`, or a resource with no timezone_offset field at all.
    """
    parsed = config.parse_iso_millis(iso_utc)
    if parsed is None or not offset:
        return ""
    try:
        sign = 1 if offset[0] == "+" else -1
        hours, minutes = offset[1:].split(":")
        delta = dt.timedelta(hours=int(hours), minutes=int(minutes)) * sign
    except (ValueError, IndexError):
        return ""
    local = parsed + delta
    return local.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------
# Recovery — keyed by cycle_id (recovery has no `id` field of its own).
# ---------------------------------------------------------------------------
RECOVERY_COLUMNS = (
    "cycle_id", "updated_at", "sleep_id", "created_at", "score_state",
    "user_calibrating", "recovery_score", "resting_heart_rate",
    "hrv_rmssd_ms", "spo2_percentage", "skin_temp_celsius",
)


def _flatten_recovery(r: dict[str, Any]) -> list[Any]:
    return [
        _g(r, "cycle_id"),
        _g(r, "updated_at"),
        _g(r, "sleep_id"),
        _g(r, "created_at"),
        _g(r, "score_state"),
        _bool_str(_g(r, "score", "user_calibrating", default=None)),
        _g(r, "score", "recovery_score"),
        _g(r, "score", "resting_heart_rate"),
        _g(r, "score", "hrv_rmssd_milli"),
        _g(r, "score", "spo2_percentage"),
        _g(r, "score", "skin_temp_celsius"),
    ]


# ---------------------------------------------------------------------------
# Sleep — keyed by id (uuid).
# ---------------------------------------------------------------------------
SLEEP_COLUMNS = (
    "id", "updated_at", "cycle_id", "created_at", "start", "end",
    "start_local", "end_local", "timezone_offset", "nap", "score_state",
    "sleep_performance_percentage", "sleep_efficiency_percentage",
    "sleep_consistency_percentage", "respiratory_rate",
    "total_in_bed_time_hours", "total_awake_time_hours",
    "total_light_sleep_time_hours", "total_slow_wave_sleep_time_hours",
    "total_rem_sleep_time_hours", "total_no_data_time_hours",
    "sleep_cycle_count", "disturbance_count",
    "sleep_needed_baseline_hours", "need_from_sleep_debt_hours",
    "need_from_recent_strain_hours", "need_from_recent_nap_hours",
)


def _flatten_sleep(r: dict[str, Any]) -> list[Any]:
    start, end = _g(r, "start"), _g(r, "end")
    offset = _g(r, "timezone_offset")
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "cycle_id"),
        _g(r, "created_at"),
        start,
        end,
        _local_str(start, offset),
        _local_str(end, offset),
        offset,
        _bool_str(_g(r, "nap", default=None)),
        _g(r, "score_state"),
        _g(r, "score", "sleep_performance_percentage"),
        _g(r, "score", "sleep_efficiency_percentage"),
        _g(r, "score", "sleep_consistency_percentage"),
        _g(r, "score", "respiratory_rate"),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_in_bed_time_milli")),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_awake_time_milli")),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_light_sleep_time_milli")),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_slow_wave_sleep_time_milli")),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_rem_sleep_time_milli")),
        _ms_to_hours(_g(r, "score", "stage_summary", "total_no_data_time_milli")),
        _g(r, "score", "stage_summary", "sleep_cycle_count"),
        _g(r, "score", "stage_summary", "disturbance_count"),
        _ms_to_hours(_g(r, "score", "sleep_needed", "baseline_milli")),
        _ms_to_hours(_g(r, "score", "sleep_needed", "need_from_sleep_debt_milli")),
        _ms_to_hours(_g(r, "score", "sleep_needed", "need_from_recent_strain_milli")),
        _ms_to_hours(_g(r, "score", "sleep_needed", "need_from_recent_nap_milli")),
    ]


# ---------------------------------------------------------------------------
# Workouts — keyed by id (uuid).
# ---------------------------------------------------------------------------
WORKOUT_COLUMNS = (
    "id", "updated_at", "created_at", "start", "end", "start_local", "end_local",
    "timezone_offset", "sport_name", "sport_id", "score_state", "strain",
    "average_heart_rate", "max_heart_rate", "calories", "percent_recorded",
    "distance_km", "altitude_gain_meter", "altitude_change_meter",
    "zone_zero_minutes", "zone_one_minutes", "zone_two_minutes",
    "zone_three_minutes", "zone_four_minutes", "zone_five_minutes",
)


def _flatten_workout(r: dict[str, Any]) -> list[Any]:
    start, end = _g(r, "start"), _g(r, "end")
    offset = _g(r, "timezone_offset")
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "created_at"),
        start,
        end,
        _local_str(start, offset),
        _local_str(end, offset),
        offset,
        _g(r, "sport_name"),
        _g(r, "sport_id"),
        _g(r, "score_state"),
        _g(r, "score", "strain"),
        _g(r, "score", "average_heart_rate"),
        _g(r, "score", "max_heart_rate"),
        _kj_to_kcal(_g(r, "score", "kilojoule")),
        _g(r, "score", "percent_recorded"),
        _m_to_km(_g(r, "score", "distance_meter")),
        _g(r, "score", "altitude_gain_meter"),
        _g(r, "score", "altitude_change_meter"),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_zero_milli")),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_one_milli")),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_two_milli")),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_three_milli")),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_four_milli")),
        _ms_to_minutes(_g(r, "score", "zone_durations", "zone_five_milli")),
    ]


# ---------------------------------------------------------------------------
# Cycles — keyed by id (int64). end is null while the cycle is in progress.
# ---------------------------------------------------------------------------
CYCLE_COLUMNS = (
    "id", "updated_at", "created_at", "start", "end", "start_local", "end_local",
    "timezone_offset", "score_state", "strain", "calories",
    "average_heart_rate", "max_heart_rate",
)


def _flatten_cycle(r: dict[str, Any]) -> list[Any]:
    start, end = _g(r, "start"), _g(r, "end")  # end: None -> "" for an in-progress cycle
    offset = _g(r, "timezone_offset")
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "created_at"),
        start,
        end,
        _local_str(start, offset),
        _local_str(end, offset),  # "" for an in-progress cycle, same as `end`
        offset,
        _g(r, "score_state"),
        _g(r, "score", "strain"),
        _kj_to_kcal(_g(r, "score", "kilojoule")),
        _g(r, "score", "average_heart_rate"),
        _g(r, "score", "max_heart_rate"),
    ]


RECOVERY = Resource(config.TAB_RECOVERY, "cycle_id", RECOVERY_COLUMNS, _flatten_recovery)
SLEEP = Resource(config.TAB_SLEEP, "id", SLEEP_COLUMNS, _flatten_sleep)
WORKOUT = Resource(config.TAB_WORKOUTS, "id", WORKOUT_COLUMNS, _flatten_workout)
CYCLE = Resource(config.TAB_CYCLES, "id", CYCLE_COLUMNS, _flatten_cycle)

ALL_RESOURCES = (RECOVERY, SLEEP, WORKOUT, CYCLE)


# ---------------------------------------------------------------------------
# Weekly summary tab
# ---------------------------------------------------------------------------
SUMMARY_COLUMNS = (
    "week_start", "week_end", "generated_at", "days_with_recovery",
    "recovery_mean", "recovery_min", "recovery_max", "hrv_mean", "rhr_mean",
    "sleep_hours_mean", "sleep_performance_mean", "sleep_debt_hours_mean",
    "strain_mean", "strain_total", "workout_count", "workout_calories_total",
    "recovery_delta_vs_prior_week", "hrv_delta_vs_prior_week",
    "sleep_hours_delta_vs_prior_week", "narrative",
)
