#!/usr/bin/env bash
#
# Stop — run the unit suite before the turn is allowed to end.
#
# Exit 2 blocks the stop and hands the failure back to Claude, which then
# fixes and re-runs. Bounded by MAX_ATTEMPTS so a genuinely stuck failure
# cannot loop forever; after that the turn ends and the human decides.

set -uo pipefail

MAX_ATTEMPTS=3

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=lib.sh
. "$ROOT/.claude/hooks/lib.sh"

INPUT="$(cat)"
HOOK_SESSION="$(jq -r '.session_id // "nosession"' <<<"$INPUT")"

PYTEST="$ROOT/.tox/unit/bin/pytest"
if [ ! -x "$PYTEST" ]; then
    warn_once unit \
        "The unit-test gate is being SKIPPED: .tox/unit is not built, so
turns can end with a red suite and nothing will say so. Build it with
'tox -e unit' to turn the gate back on."
    exit 0
fi

# Nothing to test if no Python changed — keeps ordinary chat turns instant.
changed="$(
    git -C "$ROOT" diff --name-only HEAD -- '*.py'
    git -C "$ROOT" ls-files --others --exclude-standard -- '*.py'
)"
[ -n "$changed" ] || exit 0

session="$(jq -r '.session_id // "nosession"' <<<"$INPUT")"
counter="${TMPDIR:-/tmp}/warble-stop-hook-${session}"

# -x so a failure comes back in seconds rather than a full suite run, and
# no:warnings because this tree emits hundreds of driver DeprecationWarnings
# that would otherwise bury the one line that matters.
output="$(cd "$ROOT" && "$PYTEST" tests/unit -x -q --tb=short \
          -p no:cacheprovider -p no:warnings --no-header \
          -k "not network" 2>&1)"
status=$?

if [ $status -eq 0 ]; then
    rm -f "$counter"
    exit 0
fi

# Some upstream tests (notably tests/unit/test_wxui_radiothread.py) are
# thread-timing sensitive and fail intermittently. Blocking the turn on those
# is a false positive, so re-run just what failed: still red means a real
# failure, green means a flake we should report rather than gate on.
failed="$(grep -E '^FAILED ' <<<"$output" | awk '{print $2}')"
if [ -n "$failed" ]; then
    # shellcheck disable=SC2086
    if (cd "$ROOT" && "$PYTEST" $failed -q --tb=short \
        -p no:cacheprovider -p no:warnings --no-header >/dev/null 2>&1); then
        rm -f "$counter"
        jq -n --arg t "$failed" \
           '{systemMessage: ("Flaky test passed on re-run: " + $t)}'
        exit 0
    fi
fi

attempts=$(( $(cat "$counter" 2>/dev/null || echo 0) + 1 ))
echo "$attempts" >"$counter"

if [ "$attempts" -gt "$MAX_ATTEMPTS" ]; then
    rm -f "$counter"
    echo "Unit tests still failing after $MAX_ATTEMPTS attempts; stopping so" \
         "a human can look." >&2
    exit 0
fi

{
    echo "Unit tests are failing (attempt $attempts/$MAX_ATTEMPTS)."
    echo "Fix the cause, then finish. Do not stop with a red suite."
    echo
    echo "$output" | tail -40
} >&2
exit 2
