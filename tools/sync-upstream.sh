#!/usr/bin/env bash
#
#  sync-upstream.sh - Merge upstream CHIRP into a local branch, applying the
#                     same GUI-drop policy that CI applies.
#
# Copyright 2026  Campbell Reed
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# CI (.github/workflows/upstream-build.yml) configures merge.ours.driver and
# drops the deleted GUI paths on every merge. A plain `git merge upstream/master`
# run by hand inherits none of that, so it will stop on modify/delete conflicts
# for files this fork removed, and will silently accept new files upstream adds
# under those paths. This script applies the same rules locally.
#
# It merges into your CURRENT branch and never pushes. Per CLAUDE.md, opening a
# PR is a deliberate, reviewed act -- this script does not do it for you.
#
# Usage:
#   tools/sync-upstream.sh              # merge upstream/master into HEAD
#   tools/sync-upstream.sh --dry-run    # report what would happen, change nothing

set -euo pipefail

UPSTREAM_REMOTE="${UPSTREAM_REMOTE:-upstream}"
UPSTREAM_BRANCH="${UPSTREAM_BRANCH:-master}"

ROOT="$(git rev-parse --show-toplevel)"
DENYLIST="$ROOT/.github/upstream-drop-paths.txt"

usage() {
    echo "usage: $(basename "$0") [--dry-run]" >&2
}

die() { echo "error: $*" >&2; exit 1; }

dry_run=0
case "${1:-}" in
    "") ;;
    --dry-run) dry_run=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 2 ;;
esac
[ "$#" -le 1 ] || { usage; exit 2; }

[ -f "$DENYLIST" ] || die "missing $DENYLIST"

if ! git -C "$ROOT" diff --quiet || ! git -C "$ROOT" diff --cached --quiet; then
    die "working tree is dirty; commit or stash first"
fi

mapfile -t drop_paths < <(grep -vE '^[[:space:]]*(#|$)' "$DENYLIST")
[ "${#drop_paths[@]}" -gt 0 ] || die "denylist is empty"

git -C "$ROOT" remote get-url "$UPSTREAM_REMOTE" >/dev/null 2>&1 ||
    die "no '$UPSTREAM_REMOTE' remote; add it with:
  git remote add $UPSTREAM_REMOTE https://github.com/kk7ds/chirp.git"

echo "Fetching $UPSTREAM_REMOTE/$UPSTREAM_BRANCH..."
git -C "$ROOT" fetch --no-tags "$UPSTREAM_REMOTE" "$UPSTREAM_BRANCH"

target="$UPSTREAM_REMOTE/$UPSTREAM_BRANCH"
branch="$(git -C "$ROOT" rev-parse --abbrev-ref HEAD)"
echo "Merging $target ($(git -C "$ROOT" rev-parse --short "$target")) into $branch"

if [ "$dry_run" -eq 1 ]; then
    echo
    echo "Dry run. Upstream paths that would be dropped:"
    git -C "$ROOT" ls-tree -r --name-only "$target" -- "${drop_paths[@]}" |
        sed 's/^/  /' || true
    echo
    echo "Files upstream changed that this fork has deleted:"
    git -C "$ROOT" diff --name-only --diff-filter=D HEAD..."$target" \
        -- "${drop_paths[@]}" | sed 's/^/  /' || true
    exit 0
fi

# Match CI: fork-owned files marked merge=ours keep the fork's version.
git -C "$ROOT" config merge.ours.driver true

# Match CI: no directory-rename detection. chirp/config.py and
# chirp/serialtrace.py came out of chirp/wxui/, so git infers chirp/wxui/ ->
# chirp/ and relocates any NEW upstream wxui file there, outside the dropped
# paths (upstream's chirp/wxui/accessibility.py became chirp/accessibility.py).
if git -C "$ROOT" -c merge.directoryRenames=false merge --no-edit --no-ff "$target"; then
    echo "Merged cleanly."
else
    unmerged="$(git -C "$ROOT" diff --name-only --diff-filter=U)"
    if [ -z "$unmerged" ]; then
        git -C "$ROOT" merge --abort || true
        die "merge failed with no unmerged paths; nothing changed"
    fi

    unexpected="$(
        comm -23 \
            <(printf '%s\n' "$unmerged" | sort -u) \
            <(git -C "$ROOT" ls-files --unmerged -- "${drop_paths[@]}" |
                cut -f2 | sort -u)
    )"
    mapfile -t unexpected_paths <<<"$unexpected"
    if [ -n "$unexpected" ]; then
        git -C "$ROOT" merge --abort || true
        echo "Real conflicts outside the dropped GUI paths:" >&2
        printf '  %s\n' "${unexpected_paths[@]}" >&2
        die "merge aborted; resolve these by hand"
    fi

    echo "All conflicts are in dropped GUI paths; resolving as deleted:"
    mapfile -t unmerged_paths <<<"$unmerged"
    printf '  %s\n' "${unmerged_paths[@]}"
    git -C "$ROOT" rm -rq --ignore-unmatch -- "${unmerged_paths[@]}"
    git -C "$ROOT" commit -q -m "Merge $target (GUI paths dropped)"
fi

# A clean merge that ADDS files under a dropped path produces no conflict, so
# this pass is required in addition to the one above.
git -C "$ROOT" rm -rq --ignore-unmatch -- "${drop_paths[@]}"
if git -C "$ROOT" diff --cached --quiet; then
    echo "No upstream GUI paths reappeared."
else
    echo "Upstream re-added these dropped paths; removing them again:"
    git -C "$ROOT" diff --cached --name-only --diff-filter=D | sed 's/^/  /'
    git -C "$ROOT" commit -q -m "Drop upstream GUI paths"
fi

echo
echo "Done. Run the gates before opening a PR:"
echo "  tox -e style && tox -e unit && tox -e driver"
