# Shared helpers for the validation hooks. Sourced, not executed.

# The hooks parse their JSON input with jq. Without it every hook would exit 0
# silently and everyone would believe they are covered, so say so once on
# stderr (non-blocking: the hooks still fail open).
if ! command -v jq >/dev/null 2>&1; then
    # Without jq the session id in the hook input can't be read (and the
    # hook's parent may be a throwaway wrapper shell), so warn once per user
    # every 12 hours instead.
    _jq_stamp="${TMPDIR:-/tmp}/warble-hookwarn-$(id -u)-nojq"
    if [ -z "$(find "$_jq_stamp" -mmin -720 2>/dev/null)" ]; then
        : >"$_jq_stamp" 2>/dev/null || true
        echo "warble hooks: jq is not installed, so the validation hooks are DISABLED" >&2
    fi
    unset _jq_stamp
fi

# Warn once per session that a check is being skipped.
#
# These hooks fail OPEN: a missing tox environment must not block writes, or a
# fresh clone could not even edit the file that fixes it. But failing open
# silently is worse than having no hook at all, because everyone keeps believing
# they are covered. So say so -- once, so it is a notice rather than nagging.
warn_once() {
    local key="$1" message="$2"
    local stamp="${TMPDIR:-/tmp}/warble-hookwarn-${HOOK_SESSION:-nosession}-${key}"
    [ -e "$stamp" ] && return 0
    : >"$stamp"
    jq -n --arg m "$message" '{systemMessage: $m}'
}

# First usable Python: the tox env if built, otherwise anything that can import
# chirp. The channel validator only needs the chirp package itself, so it keeps
# working on a fresh clone.
find_python() {
    local candidate
    for candidate in "$ROOT/.tox/unit/bin/python" python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           (cd "$ROOT" && "$candidate" -c 'import chirp' >/dev/null 2>&1); then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}
