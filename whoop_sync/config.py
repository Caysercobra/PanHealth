"""Central configuration: env vars, constants, tab layout.

Nothing in this module talks to the network. It only reads os.environ and
defines the fixed shape of the sheet (tab names + column headers) that the
rest of the package treats as the source of truth.
"""
from __future__ import annotations

import datetime as _dt
import os
import sys


def iso_millis(value: "_dt.datetime") -> str:
    """Format a datetime as Whoop's timestamp shape: 3-digit milliseconds,
    not Python's default 6-digit %f microseconds.
    """
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def parse_iso_millis(value: str) -> "_dt.datetime | None":
    """Inverse of iso_millis, tolerant of the trailing 'Z'. Returns None on
    an unparseable string rather than raising.
    """
    if not value:
        return None
    try:
        return _dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return None


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if value is not None:
        # A trailing newline/space is easy to pick up when a secret is
        # copy-pasted or piped in (e.g. via `gh secret set NAME < file`),
        # and Whoop's token endpoint rejects it outright rather than
        # trimming it server-side.
        value = value.strip()
    if not value:
        print(f"FATAL: required environment variable {name} is not set", file=sys.stderr)
        sys.exit(1)
    return value


def _optional_env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


# ---------------------------------------------------------------------------
# Whoop OAuth / API
# ---------------------------------------------------------------------------
WHOOP_TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
WHOOP_API_BASE = "https://api.prod.whoop.com/developer"
# Full scope list, requested once at the authorization step (see scripts/bootstrap_oauth.py).
WHOOP_SCOPE = "offline read:recovery read:cycles read:sleep read:workout"

# Whoop's documented refresh_token grant example sends scope="offline" only,
# not the full list requested at authorization time. Sending the full list
# here produced HTTP 400 invalid_request against the real API.
WHOOP_REFRESH_SCOPE = "offline"

# Verified against https://api.prod.whoop.com/developer/doc/openapi.json
WHOOP_RECOVERY_PATH = "/v2/recovery"
WHOOP_SLEEP_PATH = "/v2/activity/sleep"
WHOOP_WORKOUT_PATH = "/v2/activity/workout"
WHOOP_CYCLE_PATH = "/v2/cycle"

# Undocumented max; we ask for this and back off on 400 (see whoop_client.py).
WHOOP_PAGE_LIMIT = 25

# How far to re-request before the last-seen timestamp in the sheet, to cover
# undocumented start/end filter semantics (occurrence time vs created_at vs
# updated_at) and to catch pending records that get rescored after the fact.
LOOKBACK_DAYS = 7

# Used only when a raw tab is empty (true first run / full backfill).
FULL_BACKFILL_START = "2010-01-01T00:00:00.000Z"


def whoop_client_id() -> str:
    return _require_env("WHOOP_CLIENT_ID")


def whoop_client_secret() -> str:
    return _require_env("WHOOP_CLIENT_SECRET")


def whoop_refresh_token() -> str:
    return _require_env("WHOOP_REFRESH_TOKEN")


# ---------------------------------------------------------------------------
# GitHub (for persisting the rotated refresh token)
# ---------------------------------------------------------------------------
def github_repository() -> str:
    """owner/repo, e.g. from GITHUB_REPOSITORY (set automatically in Actions)."""
    return _require_env("GITHUB_REPOSITORY")


def github_pat() -> str:
    return _require_env("GH_PAT")


GITHUB_API_BASE = "https://api.github.com"
GITHUB_SECRET_NAME = "WHOOP_REFRESH_TOKEN"


# ---------------------------------------------------------------------------
# Google Sheets
# ---------------------------------------------------------------------------
def google_service_account_json() -> str:
    return _require_env("GOOGLE_SERVICE_ACCOUNT_JSON")


def google_sheet_id() -> str:
    return _require_env("GOOGLE_SHEET_ID")


# ---------------------------------------------------------------------------
# Tab names
# ---------------------------------------------------------------------------
TAB_RECOVERY = "whoop_recovery"
TAB_SLEEP = "whoop_sleep"
TAB_WORKOUTS = "whoop_workouts"
TAB_CYCLES = "whoop_cycles"
TAB_SUMMARY = "weekly_summary"

RAW_TABS = (TAB_RECOVERY, TAB_SLEEP, TAB_WORKOUTS, TAB_CYCLES)
