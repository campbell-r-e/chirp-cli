# CLAUDE.md — warble

## What this project is

A fork of the official CHIRP project (`kk7ds/chirp`) that adds a command-line interface,
branded **warble** (`warble`). Upstream CHIRP is a
GUI-first radio programming tool; this fork's reason for existing is the CLI layer on top
of it.

Upstream's older flag-based CLI (`chirpc`, `chirp/cli/main.py`) is not part of this fork:
it is on the drop list, so warble is the only CLI.

Remotes:

- `origin` — `campbell-r-e/warble` (this fork)
- `upstream` — `kk7ds/chirp` (official CHIRP)

Default branch is **`master`**, not `main`.

### `upstream` is read-only. Never contribute up.

`upstream` exists to **fetch from, and nothing else.** This fork does not send work to the
official CHIRP project. Every PR, push, and branch belongs to `origin`.

Allowed against `upstream`: `git fetch upstream`, `git log`, `git diff`, reading code.

Never against `upstream`: `git push`, `gh pr create`, `gh issue create`, or anything else
that writes. If a task seems to call for upstreaming a change, stop and ask Campbell.

**This is easy to get wrong by accident.** With two remotes and no default set, `gh`
resolves to the parent repository — so a bare `gh pr create` in this repo targets
`kk7ds/chirp`, not the fork. It fails with a misleading error (`No commits between master
and <branch>`) that reads like a branch problem rather than a wrong-repo problem. Always
pass the repo explicitly:

```bash
gh pr create --repo campbell-r-e/warble --base master ...
```

Or set the default once so the trap is disarmed for good:

```bash
gh repo set-default campbell-r-e/warble
```

## The load-bearing rule

**Never merge anything. Always open a PR and let Campbell review and merge.**

This applies to feature work, fixes, and upstream integration alike. If a task seems to
call for merging, stop and open a PR instead.

## Rules

### 1. Branching and merging

- Branch from `master` for every new feature or fix.
- When complete, open a PR into `master`.
- **Do not merge the PR.** Campbell reviews and merges himself.

### 2. Gate before opening a PR

All of the following must pass. Lint and type-check both live in the `style` target:

```bash
tox -e style    # cpep8 (flake8/pep8) + mypy (config in pyproject.toml)
tox -e unit     # pytest tests/unit
```

Driver tests (`tox -e driver`, or `fast-driver` sharded in CI) are heavier; run them when
touching driver code. CI (`.github/workflows/py3-test.yaml`) runs `style`, `unit`
(with `-k "not network"`), and sharded `fast-driver`.

### 3. Hardware safety

**Never write to a radio without asking Campbell first.**

Reads, backups, and image inspection are fine. Any operation that writes to a physical
device requires an explicit confirmation step — no exceptions, no "it's probably fine
because it's the same model."

### 4. Licensing

All files are **GPL**. New files carry the GPL header, and any dependency added must be
GPL-compatible.

**No CHIRP branding in anything a user sees.** Warble's CLI output and `--help`, `--version`,
log names, backup filenames, `README.md`, `chirp/cli/README.md`, package metadata and the
warble skill never mention CHIRP. The only references allowed are legal ones: copyright
headers, `COPYING`, `NOTICE`, and the License section of `README.md`. The internal Python
package stays named `chirp` (that is what keeps upstream merges working), and upstream's
own files are left as they are.

### 5. Upstream integration — how it actually works

`.github/workflows/upstream-build.yml` maintains a mutable **`build`** branch that carries
this fork's `master` with upstream CHIRP's `master` merged in, so incoming upstream
changes can be tested before they touch `master`.

- Runs **daily at 06:17 UTC**, on every push to `master`, and on manual dispatch.
- The `build` branch is **regenerated and force-pushed on every run.**
- **Nothing lands on `master` automatically.** No PR is opened by this workflow.

Consequences for an agent:

- **Never base work on `build`** — its history is rewritten daily and your branch will be
  orphaned.
- Reconciling upstream changes into `master` is a deliberate, reviewed act. Open a PR;
  never auto-merge.

#### The GUI drop policy

This fork is CLI-only, but `chirp/wxui/` is alive and actively developed upstream. Every
sync has to discard it, in two different ways:

- **Modify/delete** — upstream edits a file we deleted. Git conflicts, and
  `.gitattributes merge=ours` does **not** help (that driver only fires on content
  conflicts in files present on both sides). Resolved by staying deleted, but only when
  *every* unmerged path is on the denylist. A conflict anywhere else still fails the run.
- **Silent resurrection** — upstream *adds* a file under a dropped path. No conflict, the
  merge succeeds, the GUI partially returns and nothing fails. So the deletions are
  re-applied unconditionally after every successful merge.

The removed paths live in **`.github/upstream-drop-paths.txt`**, read by both CI and
`tools/sync-upstream.sh`. Edit that file, not the two consumers.

`pyproject.toml` is marked `merge=ours` in `.gitattributes`: it carries the warble
packaging, so upstream edits to it (dependencies, test extras, `[tool.mypy]`) never merge
on their own. Check `git log upstream/master -- pyproject.toml` on each sync and port them
by hand.

**Merging upstream by hand? Use `tools/sync-upstream.sh`.** A plain `git merge
upstream/master` inherits none of this and will either stop on a modify/delete conflict
or quietly let the GUI back in.

`tests/unit/test_no_wx.py` is the backstop: if the policy ever misses something, the unit
suite fails instead of the GUI silently returning.

### 6. Where code goes

Upstream shipped the CLI skeleton; warble is built inside it. The split matters, because
every edit to an upstream file is a conflict on the next upstream sync.

**Warble's code (edit freely):**

- `chirp/cli/commands/` — new CLI functionality goes here, one module per command
  (`banner`, `bootscreen`, `channels`, `config`, `download`, `program`, `query`, `radios`,
  `upload`)
- `chirp/cli/app.py`, `chirp/cli/output.py`, `chirp/cli/radio_io.py`, `chirp/cli/banner.py` —
  shared CLI plumbing (`banner.py` holds the one copy of the ASCII bird)
- `skills/warble/` — the warble skill. `.claude/skills/warble` is a symlink to it, so edit
  only `skills/warble/`. On Windows, clone with `git config core.symlinks true` (needs
  developer mode); otherwise the link checks out as a small text file.
- `chirp/services/` — the headless, UI-agnostic service layer (`query`, `bands`,
  `errors`). **Risky logic belongs here, not in a command module.** Raises `ServiceError`
  subclasses that the CLI maps to its own contract. It no longer has a second frontend,
  but staying UI-agnostic is what keeps it testable without a radio.

**Upstream's (do not modify):**

- `chirp/cli/experttune.py`, `chirp/cli/__init__.py`
- The rest of the `chirp/` tree — drivers, `chirp_common.py`, bandplans

**Deleted here, alive upstream:**

- `chirp/wxui/` and the desktop packaging — see the GUI drop policy in §5. Do not
  re-add them by hand; adding something back means removing it from
  `.github/upstream-drop-paths.txt`, which is a deliberate act.
- `chirp/config.py` was rescued out of `chirp/wxui/` and is upstream-maintained at its
  old path. Upstream fixes arrive as modify/delete conflicts and must be ported by hand.
  (`chirp/serialtrace.py` was rescued the same way, but upstream has since moved it to
  `chirp/serialtrace.py` too, so it merges normally; only its `config` import differs.)

If a change genuinely requires touching an upstream file, say so explicitly in the PR so
the upstream-sync cost is a decision rather than a surprise.
