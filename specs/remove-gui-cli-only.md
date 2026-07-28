# Spec: Remove the wxPython GUI — make Warble CLI-only

**Status:** draft, awaiting review
**Branch:** `remove-gui` (from `master`) → PR into `master`. **Do not merge.**

---

## Context

Warble is a fork of upstream CHIRP whose reason for existing is the `warble` CLI layer.
The fork currently still carries upstream's wxPython desktop app (`chirp/wxui/`, 18
modules, ~592K) and ships it as `warble-gui` / `chirp` behind a `[gui]` extra. This
change removes it: one product, one interface.

The prior position — recorded in `CLAUDE.md` and `docs/chirpcli-spec.md` — was that the
service layer in `chirp/services/` exists to be *shared by the CLI and the GUI*, and that
the GUI would be modernized in place. **This spec reverses that.** `chirp/services/`
keeps its value as the headless, testable home for risky logic; it just no longer has a
second frontend.

### The cost, stated plainly

`chirp/wxui/` is **upstream's** tree and one of the most actively developed parts of
CHIRP. Deleting it means every future upstream merge touches paths that no longer exist
here. Git handles that as a modify/delete conflict, which the existing
`.gitattributes merge=ours` mechanism **does not** resolve — that driver only fires on
content conflicts in files present on both sides. Without new tooling, the daily `build`
branch would fail on the first upstream GUI commit and keep failing.

Absorbing that cost is the substantive engineering in this change; see
[Upstream sync policy](#5-upstream-sync-policy-the-load-bearing-part).

---

## Decisions

| Question | Choice | Consequence |
|---|---|---|
| How far does removal go? | **Delete `chirp/wxui/` + add an upstream-sync policy** | Repo is genuinely CLI-only; requires the workflow changes in §5. |
| The four wx-coupled `chirp/sources/` modules | **De-wx and keep** | RadioReference + the three European sources survive as future `warble query <source>` subcommands, as `docs/chirpcli-spec.md` anticipated. |
| `warble-gui` / `chirp` console scripts | **Remove entirely** | Both become "command not found". No stubs. |
| Packaging & branding artifacts | **In scope, this change** | `snap/`, `flathub/`, `chirpwx.py`, the `[gui]`/`[wx]` extras, GUI assets in `chirp/share/`, README/docs framing, and the wx-touching tests all go together. |

---

## 1. Inventory

Three buckets. Getting the middle one right is what keeps `tox -e unit` and
`tox -e driver` green.

### 1a. Delete

| Path | Notes |
|---|---|
| `chirp/wxui/` | …except the two rescued modules in §1b. |
| `chirpwx.py` | Root GUI launcher. |
| `snap/snapcraft.yaml` | Desktop-app packaging. |
| `flathub/` | Desktop entry, AppStream metainfo, icon, `screenshots/`. |
| `chirp/share/chirp.desktop` | Desktop entry. |
| `chirp/share/com.chirpmyradio.CHIRP.metainfo.xml` | AppStream metadata. |
| `chirp/share/welcome_screen*.{png,xcf}` | GUI splash art, all locales (~14 files). |
| `chirp/share/{chirp.icns,chirp.ico,chirp.png,chirp.svg,chirp-logo.png,plus-icon.png}` | App icons. |
| `chirp/share/chirpw.1` | Man page for the GUI binary. |
| `tests/unit/test_wxui_memquery.py` | Tests a GUI module. |
| `tests/unit/test_wxui_radiothread.py` | Tests a GUI module. |

**Keep** in `chirp/share/`: `make_supported.py` and `model_alias_map.yaml` — core, used by
`tox -e makesupported`.

### 1b. Rescue — wx-free modules inside `chirp/wxui/` with non-GUI consumers

These are the trap. Both are plain Python with **no wx import at all**, and both are
depended on from outside the GUI. Deleting `chirp/wxui/` wholesale breaks the driver
test suite.

| Module | Lines | Real consumers | New home |
|---|---|---|---|
| `chirp/wxui/config.py` | 209 | `chirp/sources/radioreference.py:28` (`config.get()`), plus `serialtrace` | **`chirp/config.py`** |
| `chirp/wxui/serialtrace.py` | 186 | `tests/test_clone.py:8` (**driver suite**), `tests/unit/test_serialtrace.py`, and referenced in warble's own `chirp/cli/radio_io.py:38` docstring | **`chirp/serialtrace.py`** |

`config.py` is a `ConfigParser`-backed settings store (`ChirpConfig`,
`ChirpConfigProxy`, `get()`, `get_for_radio()`) that only ever lived under `wxui/` for
historical reasons. Promoting it to `chirp/config.py` also gives the deferred
`warble config` surface a natural home.

> **Why `chirp/config.py` and not `chirp/services/config.py`.** `chirp/services/` is for
> UI-agnostic *operations* that raise `ServiceError`; a `ConfigParser`-backed store is
> infrastructure, not an operation. More decisively, the consumer is
> `chirp/sources/radioreference.py` — putting the store under `services/` would make a
> source import from the service layer and invert the layering. It goes at the `chirp/`
> root. Do not move it.
>
> **Naming check:** `chirp/config.py` does not collide with `chirp/cli/commands/config.py`
> (the settings-tree command) — different packages, no import ambiguity. Say so in the PR
> so a reviewer doesn't have to work it out.

**Not rescued:** `chirp/wxui/radiothread.py` (129 lines) is wx-free but its only
consumers are `chirp/wxui/common.py`, `chirp/wxui/main.py`, and its own test. It goes
with the GUI.

### 1c. Keep, untouched

- `chirp/locale/` — **required by this change, not merely unaffected.** The `.po`
  catalogs translate driver and core strings, not just GUI chrome
  (`chirp/drivers/tdh8.py` uses `_()`), and the `gettext.gettext` swap in §2 reads these
  same catalogs. Removing them would regress the de-wx rather than complete it.
  Translations stay.
- Everything under `chirp/drivers/`, `chirp/sources/` (post-de-wx), `chirp/services/`,
  `chirp/cli/`.

---

## 2. De-wx `chirp/sources/`

Smaller than it looks. Four files, five lines total.

`mapy73pl.py:25`, `przemienniki_eu.py:25`, `przemienniki_net.py:25` each contain exactly:

```python
import wx
...
_ = wx.GetTranslation
```

Replace with the stdlib equivalent, which preserves translation behaviour and drops the
dependency:

```python
import gettext
_ = gettext.gettext
```

Do **not** simply delete the assignment and lean on the `_` that
`chirp/cli/app.py:41` stubs into `builtins` — that stub only exists when the module is
reached through the CLI entry point. A direct `import chirp.sources.mapy73pl` would
`NameError`. (`tox.ini`'s `[flake8] builtins = _, ngettext` means lint passes either way,
so lint will not catch this — hence the explicit note.)

`radioreference.py:21` becomes:

```python
from chirp import config          # was: from chirp.wxui import config
```

---

## 3. Packaging & entry points

**`pyproject.toml`**

- Remove from `[project.scripts]`: `warble-gui` and `chirp` (both `chirp.wxui:chirpmain`).
- Keep: `warble`, `chirpcli`, `chirpc`, `experttune`.
- Delete `[project.optional-dependencies]` entirely — both `gui` and `wx` extras.
- Update the comment above `dependencies` (currently explains why wxPython is *not* a
  core dep and points at the extra); it now just states the project is headless.

**`MANIFEST.in`** — drop the now-dead include lines:

```
include chirp/share/*.desktop
include chirp/share/*.metainfo.xml
include chirp/share/*.png
include chirp/share/*.svg
include chirp/share/*.ico
include chirp/share/*.1
```

**`setup.cfg`** — the `[bdist_rpm]` block still carries upstream's description and
packager. Out of scope to rewrite here, but note it in the PR.

---

## 4. Tests

| File | Action |
|---|---|
| `tests/unit/test_wxui_memquery.py` | Delete. |
| `tests/unit/test_wxui_radiothread.py` | Delete. |
| `tests/unit/test_serialtrace.py` | Keep; retarget import to `chirp.serialtrace`. |
| `tests/test_clone.py` | Keep; retarget import to `chirp.serialtrace`. Part of the **driver** suite, so `tox -e driver` is mandatory for this PR. |

The two deleted tests currently pass only because they stuff `MagicMock`s into
`sys.modules['wx']` before importing. Nothing else in the suite needs wxPython — it is
absent from `test-requirements.txt` and from CI, and `tox.ini`'s `sitepackages = True`
is what lets it resolve locally when a developer happens to have it.

### New guard: `tests/unit/test_no_wx.py`

Add a test that walks the installed `chirp` package and fails if any module imports `wx`
or `chirp.wxui`. This is cheap and it is the thing that catches an upstream merge
quietly reintroducing the GUI (see §5). Implement by AST-scanning source files rather
than importing them, so it stays fast and side-effect free.

---

## 5. Upstream sync policy (the load-bearing part)

The existing `.github/workflows/upstream-build.yml` merges `upstream/master` into the
fork's `master` to produce the force-pushed `build` branch, and errors out on any
conflict. Two distinct failure modes appear once the GUI is deleted:

1. **Modify/delete conflict** — upstream edits `chirp/wxui/main.py`, which we deleted.
   Git raises a conflict; `merge=ours` does not apply. The merge fails.
2. **Silent resurrection** — upstream *adds* a new file under `chirp/wxui/`. There is no
   conflict, so the merge succeeds and the GUI partially reappears in `build`. This is
   the dangerous one, because nothing fails.

### Design

Define the removed-path denylist once, in a file both CI and humans can read —
`.github/upstream-drop-paths.txt`:

```
chirp/wxui
chirpwx.py
snap
flathub
tests/unit/test_wxui_memquery.py
tests/unit/test_wxui_radiothread.py
```

Then change the merge step to:

1. Attempt the merge exactly as today.
2. **On conflict**, collect unmerged paths (`git diff --name-only --diff-filter=U`).
   - If *every* unmerged path is under the denylist → resolve by `git rm -rf` on those
     paths and commit the merge.
   - Otherwise → `git merge --abort` and fail with the current error message. Real
     conflicts must still stop the build.
3. **Unconditionally, after any successful merge** — clean or resolved — re-apply the
   deletions to catch case 2:

   ```bash
   git rm -rq --ignore-unmatch -- $(cat .github/upstream-drop-paths.txt)
   git diff --cached --quiet || git commit -m "build: drop upstream GUI paths"
   ```

4. Log which upstream GUI paths were dropped, so the `build` run shows what was
   discarded rather than hiding it.

Step 3 is not redundant with step 2 — step 2 handles conflicts, step 3 handles clean
merges that add new files. Both are required.

### Local parity

CI configures `merge.ours.driver`; local merges do not inherit any of this. Add
`tools/sync-upstream.sh` that performs the same sequence, and reference it from
`CLAUDE.md` §5 so reconciling upstream by hand follows the same rules.

`tests/unit/test_no_wx.py` (§4) is the backstop for all of the above: if the policy ever
fails to drop something, the test suite says so instead of the GUI silently returning.

---

## 6. Documentation

| File | Change |
|---|---|
| `README.md` | Drop "(and a modernized desktop app)" from the opening, the `warble-gui` / `pip install warble[gui]` sentence, and the `chirp` alias mention. Keep the "Based on CHIRP" attribution and `NOTICE` — still a GPL fork of upstream's driver base. |
| `CLAUDE.md` | §6 "Where code goes" lists `chirp/wxui/` under "Upstream's (do not modify)" — replace with a statement that it is deleted and re-dropped on sync. §5 gains a pointer to `tools/sync-upstream.sh` and the denylist. |
| `docs/chirpcli-spec.md` | Historical design doc; leave the body, add a dated note that the GUI was removed and that `chirp/services/`' second frontend no longer exists. Its reference to `chirp/wxui/query_sources.py` as the validator source-of-truth becomes a dangling pointer — restate those validator rules inline in `chirp/services/query.py`'s docstring before the file disappears. |
| `docs/rebrand-warble.md` | Its deferred snap / AppStream / desktop-id work is now moot. Mark those items closed-as-removed rather than pending. |
| `chirp/services/*.py` docstrings | Reword "shared by the CLI and the GUI" → headless service layer for the CLI. |
| `skills/` | Audit for `warble-gui` / `chirp` invocations. |

---

## 7. Verification

Gate before opening the PR (per `CLAUDE.md` §2), plus the driver suite because
`tests/test_clone.py` changes:

```bash
tox -e style     # cpep8 + mypy
tox -e unit
tox -e driver    # mandatory here: test_clone.py imports the relocated serialtrace
```

Additional checks specific to this change:

1. **Clean-environment install** — in a fresh venv with wxPython *absent*:
   `pip install .` → `warble --json radios list` returns a valid envelope, exit 0.
2. **Entry points gone** — `warble-gui` and `chirp` are not on `PATH` after install.
3. **No wx anywhere** — `tests/unit/test_no_wx.py` passes; `grep -rE '^\s*(import|from)\s+(wx|chirp\.wxui)' chirp/ tests/` returns nothing.
4. **Sync policy dry-run** — run the modified `upstream-build.yml` logic locally against
   current `upstream/master` and confirm `build` is produced with no `chirp/wxui/`
   present. Ideally also test the conflict path by cherry-picking an upstream GUI commit.
5. **Package contents** — `python -m build` then inspect the sdist/wheel for any
   remaining GUI asset.

---

## 8. Phases

Sequenced so the tree is never broken between commits:

1. **Rescue** — move `config.py` and `serialtrace.py` to `chirp/`, update all importers
   (including inside `chirp/wxui/`, which still exists at this point). Suite stays green.
2. **De-wx sources** — the `gettext` swap + `radioreference` import. Suite stays green.
3. **Delete the GUI** — `chirp/wxui/`, `chirpwx.py`, the two wx tests, GUI assets in
   `chirp/share/`, `snap/`, `flathub/`.
4. **Packaging** — `pyproject.toml` scripts and extras, `MANIFEST.in`.
5. **Guard + sync policy** — `tests/unit/test_no_wx.py`, denylist file,
   `upstream-build.yml`, `tools/sync-upstream.sh`.
6. **Docs** — README, CLAUDE.md, spec notes, service docstrings, skills audit.

---

## 9. Risks

- **Upstream divergence widens permanently.** Every upstream GUI commit is now discarded
  rather than merged. That is the intent, but it means the fork can no longer be
  described as "CHIRP plus a CLI" — it is a CLI-only derivative. The `NOTICE` attribution
  and GPL obligations are unchanged.
- **`chirp/wxui/config.py` is upstream-maintained.** After relocation to `chirp/config.py`,
  upstream fixes to it will land as modify/delete conflicts on the old path and must be
  ported by hand. Worth a comment at the top of the relocated file recording its origin.
- **Someone wants the GUI back.** Recovery is `git revert` plus reinstating the extras;
  the deleted tree remains in history. Low risk, but the denylist makes re-adoption a
  deliberate act rather than an accident.

---

## Out of scope

- Removing `chirp/locale/` or the translation machinery.
- Rewriting `setup.cfg`'s `[bdist_rpm]` metadata.
- Touching `chirpc` (`chirp/cli/main.py`) or `experttune` — upstream's, still shipped.
- Building the `warble config` command on the relocated `chirp/config.py`.
- Any new CLI functionality. This change removes; it does not add.
