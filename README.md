# Whoop → Google Sheets sync

Personal automation that pulls your Whoop data (recovery, sleep, workouts,
cycles) into a Google Sheet on a schedule via GitHub Actions, and writes a
weekly stats summary to a separate tab. Polling only — no webhooks, no
public endpoint.

- `whoop_sync/daily.py` — deterministic, no LLM calls. Fetches new/updated
  records since the last run and upserts them into the raw tabs.
- `whoop_sync/weekly.py` — reads the raw tabs (read-only) and writes stats
  (and, if you wire one in later, an AI narrative) to `weekly_summary` only.

## API endpoints used

Verified directly against Whoop's published OpenAPI spec
(`https://api.prod.whoop.com/developer/doc/openapi.json`) and the OAuth /
pagination docs at developer.whoop.com — not assumed. See the endpoint table
and the "Uncertainties" section in the implementation plan for what is and
isn't documented.

## One-time setup

1. **Create a Whoop developer app** at https://developer.whoop.com. Set the
   redirect URI to `http://localhost:8080/callback`. Note the client ID and
   secret.

2. **Bootstrap OAuth locally** (not in CI):

   ```bash
   pip install -r requirements.txt
   WHOOP_CLIENT_ID=... WHOOP_CLIENT_SECRET=... python scripts/bootstrap_oauth.py
   ```

   This opens a browser for Whoop consent (with the `offline` scope, required
   for a refresh token to be issued at all), catches the redirect locally,
   and prints your initial refresh token. Copy it — you'll paste it into a
   GitHub secret in step 5.

3. **Create a Google Cloud service account**, enable the Google Sheets API
   for its project, and download a JSON key.

4. **Share your target Google Sheet** with the service account's email
   address (`...@...iam.gserviceaccount.com`) as **Editor**. The sheet's ID
   is the long string in its URL between `/d/` and `/edit`.

5. **Create a fine-grained GitHub PAT** scoped to this repo only, with
   **Secrets: read and write** permission. This is required because the
   default `GITHUB_TOKEN` cannot write repo secrets, and the daily job needs
   to persist Whoop's rotated refresh token somewhere before the next run.

6. **Add these repository secrets** (Settings → Secrets and variables →
   Actions):

   | Secret | Value |
   |---|---|
   | `WHOOP_CLIENT_ID` | from step 1 |
   | `WHOOP_CLIENT_SECRET` | from step 1 |
   | `WHOOP_REFRESH_TOKEN` | printed by `bootstrap_oauth.py` in step 2 |
   | `GH_PAT` | from step 5 |
   | `GOOGLE_SERVICE_ACCOUNT_JSON` | the full contents of the JSON key from step 3 |
   | `GOOGLE_SHEET_ID` | from step 4 |

7. **Run both workflows manually** once via the Actions tab
   (`workflow_dispatch`) before trusting the cron schedule. The first daily
   run does a full historical backfill and can take a while depending on how
   much Whoop history you have (rate-limited, paced conservatively).

## Why the refresh token needs special handling

Whoop invalidates your refresh token the moment it's used to get a new
access token, and issues a new refresh token in the same response. If that
new token isn't saved somewhere the next scheduled run can read, the
automation breaks permanently — there's no way to "just try the old token
again." `daily.py` persists the rotated token to the `WHOOP_REFRESH_TOKEN`
GitHub secret *before* doing anything else, and aborts the whole run if that
write fails, rather than risk fetching data with a token that's about to be
worthless.

If the daily job ever starts failing with an auth error and re-running
doesn't help, re-run `scripts/bootstrap_oauth.py` and update the secret by
hand.

## Rerun safety

Every raw tab's column A is a stable Whoop-issued ID (or `cycle_id` for
recovery, which has no ID of its own) and column B is `updated_at`. Each run
reads just those two columns, then appends genuinely new rows and only
overwrites a row in place if `updated_at` actually changed. Running the
daily job twice back-to-back produces zero additional writes on the second
pass.

## Pending recovery data

Today's recovery score isn't computed until last night's sleep cycle closes.
Rows for a not-yet-scored cycle are still written, with `score_state` set to
`PENDING_SCORE` (or `UNSCORABLE`) and score columns left blank — this is
normal, not a failure. A 7-day lookback window on every fetch means the same
row gets picked up and updated in place once Whoop finishes scoring it.

## Schema notes worth knowing

- Daily **strain** and average/max heart rate live on the **Cycle** object,
  not on Recovery — that's why there's a `whoop_cycles` tab.
- Recovery has no `id` field; it's one-per-cycle, keyed by `cycle_id`.
- An in-progress cycle has `end: null` (blank cell) until it closes.
