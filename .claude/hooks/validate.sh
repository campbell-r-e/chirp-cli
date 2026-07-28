#!/usr/bin/env bash
#
# PostToolUse(Write|Edit) — validate whatever file was just written.
#
# Exit 2 hands stderr back to Claude as a blocking error, so the agent sees
# the diagnostic and corrects it without the user having to notice.
#
# Everything degrades to "do nothing" if the tox envs are not built, so this
# is safe to commit and safe for a fresh clone.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FILE="$(jq -r '.tool_response.filePath // .tool_input.file_path // empty')"

[ -n "$FILE" ] && [ -f "$FILE" ] || exit 0

# Only police files inside this repo.
case "$FILE" in
    "$ROOT"/*) REL="${FILE#"$ROOT"/}" ;;
    *) exit 0 ;;
esac

STYLE="$ROOT/.tox/style/bin"
UNIT="$ROOT/.tox/unit/bin"
out=""
rc=0

case "$FILE" in
*.py)
    [ -x "$STYLE/flake8" ] || exit 0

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
            out="$("$STYLE/mypy" --config-file "$ROOT/.mypy.ini" \
                   "$FILE" 2>&1)" || rc=1
            ;;
        esac
    fi
    ;;
*.csv)
    [ -x "$UNIT/python" ] || exit 0
    out="$("$UNIT/python" "$ROOT/.claude/hooks/validate_channels.py" \
           "$FILE" 2>&1)" || rc=1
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
