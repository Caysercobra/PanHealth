"""Google Sheets access via a service account, plus the upsert/dedup logic.

Dedup design: column A of every raw tab is a stable natural key (cycle_id /
id), column B is updated_at. Each run reads only columns A:B in one values.get,
then classifies every fetched record as append / update / skip. Re-running
the same fetch twice produces zero writes on the second pass.
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from google.oauth2 import service_account
from googleapiclient.discovery import build

from whoop_sync import config

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def get_sheets_service():
    info = json.loads(config.google_service_account_json())
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


class SheetClient:
    def __init__(self, service=None):
        self.service = service or get_sheets_service()
        self.spreadsheet_id = config.google_sheet_id()
        self._sheet_id_cache: dict[str, int] | None = None

    # -- Tab management -----------------------------------------------
    def _existing_tab_titles(self) -> dict[str, int]:
        if self._sheet_id_cache is None:
            meta = self.service.spreadsheets().get(
                spreadsheetId=self.spreadsheet_id, fields="sheets(properties(sheetId,title))"
            ).execute()
            self._sheet_id_cache = {
                s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])
            }
        return self._sheet_id_cache

    def ensure_tab(self, tab: str, header: tuple[str, ...]) -> None:
        """Create the tab with a header row if it doesn't exist yet.

        Never re-writes the header on an existing tab.
        """
        titles = self._existing_tab_titles()
        if tab in titles:
            return

        self.service.spreadsheets().batchUpdate(
            spreadsheetId=self.spreadsheet_id,
            body={"requests": [{"addSheet": {"properties": {"title": tab}}}]},
        ).execute()
        self._sheet_id_cache = None  # invalidate cache

        self.service.spreadsheets().values().update(
            spreadsheetId=self.spreadsheet_id,
            range=f"'{tab}'!A1",
            valueInputOption="RAW",
            body={"values": [list(header)]},
        ).execute()

    # -- Reading --------------------------------------------------------
    def read_key_column(self, tab: str) -> dict[str, tuple[int, str]]:
        """Return {key: (1-indexed row number, updated_at)} for an existing tab.

        Row 1 is the header, so data starts at row 2. Only columns A:B are
        read to keep this cheap even for a large backfilled tab.
        """
        result = self.service.spreadsheets().values().get(
            spreadsheetId=self.spreadsheet_id, range=f"'{tab}'!A2:B"
        ).execute()
        rows = result.get("values", [])

        index: dict[str, tuple[int, str]] = {}
        for i, row in enumerate(rows):
            key = row[0] if len(row) > 0 else ""
            updated_at = row[1] if len(row) > 1 else ""
            if key:
                index[str(key)] = (i + 2, updated_at)
        return index

    def read_tab(self, tab: str) -> list[list[Any]]:
        """Read the full tab (including header) as a list of rows. Read-only."""
        result = self.service.spreadsheets().values().get(
            spreadsheetId=self.spreadsheet_id, range=f"'{tab}'"
        ).execute()
        return result.get("values", [])

    # -- Writing (upsert) -------------------------------------------------
    def upsert_rows(
        self, tab: str, key_index: dict[str, tuple[int, str]], rows: Iterable[list[Any]]
    ) -> tuple[int, int]:
        """Append new rows / update changed rows in place. Returns (n_appended, n_updated).

        rows: flattened records where row[0] is the key and row[1] is updated_at,
        matching the tab's column layout.
        """
        to_append: list[list[Any]] = []
        updates: list[dict[str, Any]] = []

        for row in rows:
            key = str(row[0])
            updated_at = row[1]
            existing = key_index.get(key)

            if existing is None:
                to_append.append(row)
            elif existing[1] != updated_at:
                row_number = existing[0]
                updates.append(
                    {
                        "range": f"'{tab}'!A{row_number}",
                        "values": [row],
                    }
                )
            # else: identical updated_at -> skip, no write

        if updates:
            self.service.spreadsheets().values().batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={"valueInputOption": "RAW", "data": updates},
            ).execute()

        if to_append:
            self.service.spreadsheets().values().append(
                spreadsheetId=self.spreadsheet_id,
                range=f"'{tab}'!A1",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": to_append},
            ).execute()

        return len(to_append), len(updates)
