"""Whoop API v2 client: OAuth refresh + rate-limited paginated collection GETs.

Paths verified directly against https://api.prod.whoop.com/developer/doc/openapi.json
on 2026-08-24 -- not assumed from general knowledge (see plan doc for the table).
"""
from __future__ import annotations

import time
from typing import Any, Iterator

import requests

from whoop_sync import config

# Conservative pacing. Whoop's own rate-limiting docs page doesn't publish a
# number in the fetched content; ~100 req/min appears in third-party sources
# only, so this stays well under that with 429 handling as the real backstop.
_MIN_SECONDS_BETWEEN_REQUESTS = 0.7


class WhoopAuthError(RuntimeError):
    pass


class WhoopAPIError(RuntimeError):
    pass


class WhoopClient:
    def __init__(self, refresh_token: str):
        self._client_id = config.whoop_client_id()
        self._client_secret = config.whoop_client_secret()
        self._refresh_token_sent = refresh_token
        self.rotated_refresh_token: str | None = None
        self._access_token: str | None = None
        self._last_request_at = 0.0
        self._session = requests.Session()

    # -- Auth -----------------------------------------------------------
    def authenticate(self) -> None:
        """Exchange the refresh token for a new access token.

        Whoop rotates the refresh token on every use. If the response's
        refresh_token differs from what we sent, it's stashed on
        self.rotated_refresh_token for the caller to persist BEFORE any
        data fetching happens.
        """
        resp = requests.post(
            config.WHOOP_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": self._refresh_token_sent,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "scope": config.WHOOP_REFRESH_SCOPE,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
        if resp.status_code != 200:
            # Body on a failed token grant is {"error": ..., "error_description": ...} --
            # no token/secret values in it, safe to surface for diagnostics.
            raise WhoopAuthError(
                f"Whoop token refresh failed: HTTP {resp.status_code} {resp.reason} -- {resp.text[:1000]}"
            )
        data = resp.json()
        self._access_token = data["access_token"]
        new_refresh = data.get("refresh_token")
        if new_refresh and new_refresh != self._refresh_token_sent:
            self.rotated_refresh_token = new_refresh

    def _auth_headers(self) -> dict[str, str]:
        if not self._access_token:
            raise WhoopAuthError("authenticate() must be called before making API requests")
        return {"Authorization": f"Bearer {self._access_token}"}

    # -- Rate-limited GET -------------------------------------------------
    def _throttled_get(self, url: str, params: dict[str, Any]) -> requests.Response:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < _MIN_SECONDS_BETWEEN_REQUESTS:
            time.sleep(_MIN_SECONDS_BETWEEN_REQUESTS - elapsed)

        for attempt in range(1, 6):
            resp = self._session.get(url, params=params, headers=self._auth_headers(), timeout=30)
            self._last_request_at = time.monotonic()

            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", 2 ** attempt))
                time.sleep(retry_after)
                continue
            if resp.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            return resp

        raise WhoopAPIError(f"Exhausted retries against {url}")

    # -- Paginated collection fetch ---------------------------------------
    def fetch_collection(
        self, path: str, *, start: str, end: str, limit: int = config.WHOOP_PAGE_LIMIT
    ) -> Iterator[dict[str, Any]]:
        """Yield every record from a v2 collection endpoint across pages.

        path is one of the WHOOP_*_PATH constants. Query params (limit,
        start, end, nextToken) are the ones verified in the OpenAPI spec.
        """
        url = f"{config.WHOOP_API_BASE}{path}"
        next_token: str | None = None
        page_limit = limit

        while True:
            params: dict[str, Any] = {"limit": page_limit, "start": start, "end": end}
            if next_token:
                params["nextToken"] = next_token

            resp = self._throttled_get(url, params)

            if resp.status_code == 400 and page_limit > 1:
                # Undocumented max `limit`; back off rather than guessing.
                page_limit = max(1, page_limit // 2)
                continue
            if resp.status_code != 200:
                raise WhoopAPIError(
                    f"GET {path} failed: HTTP {resp.status_code} {resp.reason} -- {resp.text[:300]}"
                )

            body = resp.json()
            for record in body.get("records", []):
                yield record

            next_token = body.get("next_token") or None
            if not next_token:
                return
