#!/usr/bin/env python3
"""One-time local OAuth bootstrap for the Whoop developer app.

Run this once from your machine (not in CI). It opens a browser to Whoop's
consent screen, catches the redirect on a local loopback server, exchanges
the authorization code for tokens, and prints the initial refresh token.

Copy that value into the WHOOP_REFRESH_TOKEN GitHub Actions secret. After
that, daily.py keeps it fresh on every run -- you should not need to run
this again unless the refresh token stops working (revoked, or an
undocumented expiry -- see the plan's "Uncertainties" section).

Usage:
    WHOOP_CLIENT_ID=... WHOOP_CLIENT_SECRET=... python scripts/bootstrap_oauth.py
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
SCOPE = "offline read:recovery read:cycles read:sleep read:workout"
REDIRECT_URI = "http://localhost:8080/callback"
PORT = 8080

_result: dict[str, str] = {}


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (stdlib method name)
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return

        params = urllib.parse.parse_qs(parsed.query)
        _result["code"] = params.get("code", [""])[0]
        _result["state"] = params.get("state", [""])[0]
        _result["error"] = params.get("error", [""])[0]

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Authorization complete. You can close this tab and return to the terminal.")

    def log_message(self, *args):  # silence default request logging
        return


def main() -> int:
    client_id = os.environ.get("WHOOP_CLIENT_ID")
    client_secret = os.environ.get("WHOOP_CLIENT_SECRET")
    if not client_id or not client_secret:
        print("Set WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET in your environment first.", file=sys.stderr)
        return 1

    state = secrets.token_urlsafe(24)
    auth_params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPE,
        "state": state,
    }
    auth_url = f"{AUTH_URL}?{urllib.parse.urlencode(auth_params)}"

    server = HTTPServer(("localhost", PORT), _CallbackHandler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()

    print(f"Opening browser for Whoop consent:\n{auth_url}\n")
    webbrowser.open(auth_url)

    thread.join(timeout=300)
    server.server_close()

    if not _result.get("code"):
        err = _result.get("error", "no callback received (timed out after 5 minutes)")
        print(f"FATAL: authorization did not complete: {err}", file=sys.stderr)
        return 1
    if _result.get("state") != state:
        print("FATAL: state mismatch -- possible CSRF, aborting.", file=sys.stderr)
        return 1

    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": _result["code"],
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"FATAL: token exchange failed: HTTP {resp.status_code} {resp.text[:300]}", file=sys.stderr)
        return 1

    data = resp.json()
    refresh_token = data.get("refresh_token")
    if not refresh_token:
        print(
            "FATAL: no refresh_token in the response. Confirm the 'offline' scope "
            "was granted -- Whoop only issues a refresh token when it is.",
            file=sys.stderr,
        )
        return 1

    print(f"\nSuccess. Refresh token obtained ({len(refresh_token)} chars).")

    gh_repo = os.environ.get("GH_REPO") or _infer_repo_from_git()
    if shutil.which("gh") and gh_repo:
        print(f"Setting WHOOP_REFRESH_TOKEN on {gh_repo} via `gh secret set` (piped, no manual paste)...")
        try:
            subprocess.run(
                ["gh", "secret", "set", "WHOOP_REFRESH_TOKEN", "--repo", gh_repo],
                input=refresh_token,
                text=True,
                check=True,
                capture_output=True,
            )
            print("Done -- WHOOP_REFRESH_TOKEN secret updated directly, no copy-paste involved.")
            return 0
        except subprocess.CalledProcessError as exc:
            print(f"WARNING: gh secret set failed ({exc.stderr.strip()}); falling back to manual copy.", file=sys.stderr)

    print(
        "\ngh CLI not available/repo not detected -- copy this value into the "
        "WHOOP_REFRESH_TOKEN secret yourself (avoid manual retyping across a "
        "wrapped terminal line; select-and-copy the whole line):\n"
    )
    print(refresh_token)
    print("\nDo not commit this value or paste it anywhere other than the GitHub secret.")
    return 0


def _infer_repo_from_git() -> str | None:
    try:
        url = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except subprocess.CalledProcessError:
        return None
    # Handles both git@github.com:owner/repo.git and https://github.com/owner/repo.git
    url = url.removesuffix(".git")
    if url.startswith("git@github.com:"):
        return url.removeprefix("git@github.com:")
    if "github.com/" in url:
        return url.split("github.com/", 1)[1]
    return None


if __name__ == "__main__":
    sys.exit(main())
