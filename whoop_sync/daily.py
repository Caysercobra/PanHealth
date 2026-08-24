"""Daily job: pull new/updated Whoop recovery, sleep, workout, and cycle
records and upsert them into the raw tabs.

100% deterministic. No LLM calls anywhere in this module or anything it
imports -- that boundary is enforced simply by never importing an LLM
client here.

Run: python -m whoop_sync.daily
"""
from __future__ import annotations

import datetime as dt
import sys

from whoop_sync import config, schema
from whoop_sync.sheets import SheetClient
from whoop_sync.token_store import TokenPersistError, persist_refresh_token
from whoop_sync.whoop_client import WhoopAPIError, WhoopAuthError, WhoopClient

PATH_BY_TAB = {
    config.TAB_RECOVERY: config.WHOOP_RECOVERY_PATH,
    config.TAB_SLEEP: config.WHOOP_SLEEP_PATH,
    config.TAB_WORKOUTS: config.WHOOP_WORKOUT_PATH,
    config.TAB_CYCLES: config.WHOOP_CYCLE_PATH,
}


def _iso_now() -> str:
    return config.iso_millis(dt.datetime.now(dt.timezone.utc))


def _lookback_start(max_updated_at: str) -> str:
    """Compute the fetch window start: last-seen timestamp minus LOOKBACK_DAYS,
    or the full-backfill floor if the tab is empty.
    """
    if not max_updated_at:
        return config.FULL_BACKFILL_START
    parsed = config.parse_iso_millis(max_updated_at)
    if parsed is None:
        # Unexpected timestamp format in the sheet -- fall back to full backfill
        # rather than silently narrowing the window.
        return config.FULL_BACKFILL_START
    start = parsed - dt.timedelta(days=config.LOOKBACK_DAYS)
    return config.iso_millis(start)


def sync_resource(sheet: SheetClient, whoop: WhoopClient, resource: schema.Resource) -> None:
    sheet.ensure_tab(resource.tab, resource.columns)
    key_index = sheet.read_key_column(resource.tab)

    max_updated_at = max((v[1] for v in key_index.values() if v[1]), default="")
    start = _lookback_start(max_updated_at)
    end = _iso_now()

    path = PATH_BY_TAB[resource.tab]
    rows = [resource.flatten(record) for record in whoop.fetch_collection(path, start=start, end=end)]

    n_appended, n_updated = sheet.upsert_rows(resource.tab, key_index, rows)
    n_skipped = len(rows) - n_appended - n_updated
    print(
        f"[{resource.tab}] fetched={len(rows)} appended={n_appended} "
        f"updated={n_updated} skipped={n_skipped} window=[{start}, {end}]"
    )


def main() -> int:
    refresh_token = config.whoop_refresh_token()
    whoop = WhoopClient(refresh_token)

    try:
        whoop.authenticate()
    except WhoopAuthError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 1

    # Persist the rotated refresh token BEFORE touching any data. If this
    # fails, abort immediately -- the old token is already invalid on
    # Whoop's side, so proceeding would just waste the in-memory access
    # token on data we'd have to re-fetch anyway once the token is fixed.
    if whoop.rotated_refresh_token:
        try:
            persist_refresh_token(whoop.rotated_refresh_token)
            print("Rotated Whoop refresh token persisted to GitHub secret.")
        except TokenPersistError as exc:
            print(f"FATAL: {exc}", file=sys.stderr)
            return 1
    else:
        print("Whoop did not rotate the refresh token this run; nothing to persist.")

    sheet = SheetClient()

    had_error = False
    for resource in schema.ALL_RESOURCES:
        try:
            sync_resource(sheet, whoop, resource)
        except WhoopAPIError as exc:
            # A single resource failing (e.g. transient 5xx exhausted retries)
            # shouldn't block the others from syncing.
            print(f"ERROR syncing {resource.tab}: {exc}", file=sys.stderr)
            had_error = True

    return 1 if had_error else 0


if __name__ == "__main__":
    sys.exit(main())
