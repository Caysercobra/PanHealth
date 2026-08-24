"""Per-resource column layout and record -> row flattening.

Column A of every raw tab is the natural dedup key, column B is always
`updated_at`. Field access uses .get() chains throughout because a record
whose score_state isn't SCORED has no `score` object at all (WHOOP omits it
entirely rather than sending nulls), and an in-progress cycle has `end: null`.
"""
from __future__ import annotations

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


# ---------------------------------------------------------------------------
# Recovery — keyed by cycle_id (recovery has no `id` field of its own).
# ---------------------------------------------------------------------------
RECOVERY_COLUMNS = (
    "cycle_id", "updated_at", "sleep_id", "created_at", "score_state",
    "user_calibrating", "recovery_score", "resting_heart_rate",
    "hrv_rmssd_milli", "spo2_percentage", "skin_temp_celsius",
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
    "timezone_offset", "nap", "score_state",
    "sleep_performance_percentage", "sleep_efficiency_percentage",
    "sleep_consistency_percentage", "respiratory_rate",
    "total_in_bed_time_milli", "total_awake_time_milli",
    "total_light_sleep_time_milli", "total_slow_wave_sleep_time_milli",
    "total_rem_sleep_time_milli", "total_no_data_time_milli",
    "sleep_cycle_count", "disturbance_count",
    "sleep_needed_baseline_milli", "need_from_sleep_debt_milli",
    "need_from_recent_strain_milli", "need_from_recent_nap_milli",
)


def _flatten_sleep(r: dict[str, Any]) -> list[Any]:
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "cycle_id"),
        _g(r, "created_at"),
        _g(r, "start"),
        _g(r, "end"),
        _g(r, "timezone_offset"),
        _bool_str(_g(r, "nap", default=None)),
        _g(r, "score_state"),
        _g(r, "score", "sleep_performance_percentage"),
        _g(r, "score", "sleep_efficiency_percentage"),
        _g(r, "score", "sleep_consistency_percentage"),
        _g(r, "score", "respiratory_rate"),
        _g(r, "score", "stage_summary", "total_in_bed_time_milli"),
        _g(r, "score", "stage_summary", "total_awake_time_milli"),
        _g(r, "score", "stage_summary", "total_light_sleep_time_milli"),
        _g(r, "score", "stage_summary", "total_slow_wave_sleep_time_milli"),
        _g(r, "score", "stage_summary", "total_rem_sleep_time_milli"),
        _g(r, "score", "stage_summary", "total_no_data_time_milli"),
        _g(r, "score", "stage_summary", "sleep_cycle_count"),
        _g(r, "score", "stage_summary", "disturbance_count"),
        _g(r, "score", "sleep_needed", "baseline_milli"),
        _g(r, "score", "sleep_needed", "need_from_sleep_debt_milli"),
        _g(r, "score", "sleep_needed", "need_from_recent_strain_milli"),
        _g(r, "score", "sleep_needed", "need_from_recent_nap_milli"),
    ]


# ---------------------------------------------------------------------------
# Workouts — keyed by id (uuid).
# ---------------------------------------------------------------------------
WORKOUT_COLUMNS = (
    "id", "updated_at", "created_at", "start", "end", "timezone_offset",
    "sport_name", "sport_id", "score_state", "strain", "average_heart_rate",
    "max_heart_rate", "kilojoule", "percent_recorded", "distance_meter",
    "altitude_gain_meter", "altitude_change_meter",
    "zone_zero_milli", "zone_one_milli", "zone_two_milli",
    "zone_three_milli", "zone_four_milli", "zone_five_milli",
)


def _flatten_workout(r: dict[str, Any]) -> list[Any]:
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "created_at"),
        _g(r, "start"),
        _g(r, "end"),
        _g(r, "timezone_offset"),
        _g(r, "sport_name"),
        _g(r, "sport_id"),
        _g(r, "score_state"),
        _g(r, "score", "strain"),
        _g(r, "score", "average_heart_rate"),
        _g(r, "score", "max_heart_rate"),
        _g(r, "score", "kilojoule"),
        _g(r, "score", "percent_recorded"),
        _g(r, "score", "distance_meter"),
        _g(r, "score", "altitude_gain_meter"),
        _g(r, "score", "altitude_change_meter"),
        _g(r, "score", "zone_durations", "zone_zero_milli"),
        _g(r, "score", "zone_durations", "zone_one_milli"),
        _g(r, "score", "zone_durations", "zone_two_milli"),
        _g(r, "score", "zone_durations", "zone_three_milli"),
        _g(r, "score", "zone_durations", "zone_four_milli"),
        _g(r, "score", "zone_durations", "zone_five_milli"),
    ]


# ---------------------------------------------------------------------------
# Cycles — keyed by id (int64). end is null while the cycle is in progress.
# ---------------------------------------------------------------------------
CYCLE_COLUMNS = (
    "id", "updated_at", "created_at", "start", "end", "timezone_offset",
    "score_state", "strain", "kilojoule", "average_heart_rate", "max_heart_rate",
)


def _flatten_cycle(r: dict[str, Any]) -> list[Any]:
    return [
        _g(r, "id"),
        _g(r, "updated_at"),
        _g(r, "created_at"),
        _g(r, "start"),
        _g(r, "end"),  # None -> "" for an in-progress cycle
        _g(r, "timezone_offset"),
        _g(r, "score_state"),
        _g(r, "score", "strain"),
        _g(r, "score", "kilojoule"),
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
    "strain_mean", "strain_total", "workout_count", "workout_kj_total",
    "recovery_delta_vs_prior_week", "hrv_delta_vs_prior_week",
    "sleep_hours_delta_vs_prior_week", "narrative",
)
