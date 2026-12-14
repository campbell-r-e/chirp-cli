#!/usr/bin/env bash
#
# PostToolUse(Write|Edit) — validate whatever file was just written.
#
# Exit 2 hands stderr back to Claude as a blocking error, so the agent sees
# the diagnostic and corrects it without the user having to notice.
#
# Checks that cannot run (tox env not built) are skipped rather than enforced,
# but they announce themselves once per session -- see warn_once in lib.sh.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=lib.sh
. "$ROOT/.claude/hooks/lib.sh"

INPUT="$(cat)"
FILE="$(jq -r '.tool_response.filePath // .tool_input.file_path // empty' \
        <<<"$INPUT")"
HOOK_SESSION="$(jq -r '.session_id // "nosession"' <<<"$INPUT")"

[ -n "$FILE" ] && [ -f "$FILE" ] || exit 0

# Only police files inside this repo.
case "$FILE" in
    "$ROOT"/*) REL="${FILE#"$ROOT"/}" ;;
    *) exit 0 ;;
esac

STYLE="$ROOT/.tox/style/bin"
out=""
rc=0

case "$FILE" in
*.py)
    if [ ! -x "$STYLE/flake8" ]; then
        warn_once style \
            "Python lint/type checks are being SKIPPED: .tox/style is not
built, so flake8 and mypy cannot run. Build it with 'tox -e style' to turn
the write-time check back on. Writes are not blocked meanwhile."
        exit 0
    fi

    # Honour cpep8's blacklist: those upstream drivers are known-noncompliant
    # and are not this change's problem.
    if grep -qxF "./$REL" "$ROOT/tools/cpep8.blacklist" 2>/dev/null; then
        exit 0
    fi

    out="$("$STYLE/flake8" "$FILE" 2>&1)" || rc=1

    # tox only type-checks chirp/, so neither do we.
    if [ $rc -eq 0 ] && [ -x "$STYLE/mypy" ]; then
        case "$REL" in
        chirp/*)
            out="$("$STYLE/mypy" --config-file "$ROOT/pyproject.toml" \
                   "$FILE" 2>&1)" || rc=1
            ;;
        esac
    fi
    ;;
*.csv)
    if ! PY="$(find_python)"; then
        warn_once csv \
            "Channel-CSV validation is being SKIPPED: no Python on this
machine can import the chirp package, so the coarse band and tone sanity check
will not run on write (use 'warble channels validate --for MODEL' for the
per-radio check). Writes are not blocked meanwhile."
        exit 0
    fi
    out="$("$PY" "$ROOT/.claude/hooks/validate_channels.py" "$FILE" 2>&1)" \
        || rc=1
    ;;
*.json)
    out="$(jq -e . "$FILE" 2>&1 >/dev/null)" || rc=1
    ;;
*)
    exit 0
    ;;
esac

if [ $rc -ne 0 ]; then
    printf '%s failed validation:\n\n%s\n' "$REL" "$out" >&2
    exit 2
fi
exit 0
