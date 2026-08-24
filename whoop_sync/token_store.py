"""Persist a rotated Whoop refresh token into the GitHub Actions secret store.

Whoop invalidates the previous refresh token the instant it issues a new
one, so failure to persist here means the automation is dead until a human
re-runs scripts/bootstrap_oauth.py. This module never logs the token value.
"""
from __future__ import annotations

import base64
import time

import requests
from nacl import encoding, public

from whoop_sync import config


class TokenPersistError(RuntimeError):
    """Raised when the rotated refresh token could not be saved anywhere."""


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.github_pat()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _get_public_key(repo: str) -> tuple[str, str]:
    url = f"{config.GITHUB_API_BASE}/repos/{repo}/actions/secrets/public-key"
    resp = requests.get(url, headers=_headers(), timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return data["key"], data["key_id"]


def _encrypt_secret(public_key_b64: str, secret_value: str) -> str:
    public_key = public.PublicKey(public_key_b64.encode("utf-8"), encoding.Base64Encoder())
    sealed_box = public.SealedBox(public_key)
    encrypted = sealed_box.encrypt(secret_value.encode("utf-8"))
    return base64.b64encode(encrypted).decode("utf-8")


def _put_secret(repo: str, secret_name: str, encrypted_value: str, key_id: str) -> None:
    url = f"{config.GITHUB_API_BASE}/repos/{repo}/actions/secrets/{secret_name}"
    body = {"encrypted_value": encrypted_value, "key_id": key_id}
    resp = requests.put(url, headers=_headers(), json=body, timeout=30)
    resp.raise_for_status()


def persist_refresh_token(new_refresh_token: str, *, max_attempts: int = 3) -> None:
    """Write new_refresh_token into the WHOOP_REFRESH_TOKEN repo secret.

    Raises TokenPersistError after exhausting retries. Callers MUST treat
    that as fatal for the run -- do not proceed to fetch data with a
    refresh token that only exists in memory.
    """
    repo = config.github_repository()
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            key_b64, key_id = _get_public_key(repo)
            encrypted = _encrypt_secret(key_b64, new_refresh_token)
            _put_secret(repo, config.GITHUB_SECRET_NAME, encrypted, key_id)
            return
        except requests.RequestException as exc:
            last_error = exc
            if attempt < max_attempts:
                time.sleep(2 ** attempt)

    # Never include the token value in the exception message/logs.
    raise TokenPersistError(
        f"Failed to persist rotated Whoop refresh token to GitHub secret "
        f"{config.GITHUB_SECRET_NAME!r} after {max_attempts} attempts. "
        f"The in-memory token is now the only valid refresh token -- "
        f"re-run scripts/bootstrap_oauth.py to recover. "
        f"Last error: {last_error!r}"
    ) from last_error
