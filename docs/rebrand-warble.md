# Rebrand plan — "Warble" (working name)

Status: **being implemented on branch `rebrand-proposal`.** The name is
provisional ("Warble for now"). Logo concept approved — see
[`brand/warble-appicon.svg`](brand/warble-appicon.svg) and the identity artifact.

> **Note (2026-07-28): the wxPython GUI was removed and this fork is CLI-only**
> (see `specs/remove-gui-cli-only.md`). The desktop-packaging items below are
> **closed as removed**, not pending — there is no desktop app to package, so
> there is nothing left to rebrand. The remaining deferred items still stand.

Deliberately deferred (with reasons), not oversights:
- ~~**Snap** (`snap/snapcraft.yaml`)~~ — **closed as removed (2026-07-28).**
  `snap/` is deleted; the fork ships no desktop app.
- **Runtime `--version` banner** — reads `chirp/__init__.py:CHIRP_VERSION`, an
  upstream file. Left untouched to protect mergeability; revisit with a small
  seam later. (Distribution metadata already reports `warble`.) *Still open.*
- **`chirpmyradio.com` links inside `chirp/drivers/**` and `chirp/sources/**`**
  — functional links in upstream files; rewriting them would break upstream
  merges. Left as-is. *Still open.*
- ~~**`flathub/` submission assets + full AppStream id rename**~~ — **closed as
  removed (2026-07-28).** `flathub/` and the `chirp/share/` desktop entry,
  AppStream metainfo and icons are deleted. No app-id to claim.

## 1. Decision summary

- **Product / brand name:** Warble
- **CLI command:** `warble` (aliases keep `chirpcli`/`chirpc` working — see §5)
- **PyPI / distribution name:** `warble`
- **App ID (flatpak/desktop):** `io.github.campbell-r-e.warble`
- **Version:** reset to **`v0.1.0`**, SemVer, via the existing setuptools-scm
  setup (`v*` tags only)
- **Tagline:** *A friendlier way to program your radio.*

## 2. The layered rule (what changes, what must not)

`import chirp` appears in **929 lines across 296 files**, and every upstream
driver update assumes it. So we rebrand the **product**, never the **package**.

| Layer | Today | Action |
|---|---|---|
| Importable Python package | `import chirp` | **KEEP `chirp`** — non-negotiable for upstream mergeability |
| Distribution name | `chirp` (pyproject) | → `warble` |
| CLI commands | `chirpcli`, `chirpc`, `chirp` | → `warble` (+ back-compat aliases) |
| ~~App ID~~ | `com.chirpmyradio.chirp` | **N/A — no desktop app (2026-07-28)** |
| ~~Snap name~~ | `chirp-snap` | **N/A — `snap/` removed (2026-07-28)** |
| Homepage / URLs | `chirpmyradio.com` (24 refs) | → project URLs; keep one attribution link |
| Runtime version string | `CHIRP_VERSION = "py3dev"` | → Warble version + CHIRP base note |
| Copyright headers | per-file GPL notices | **KEEP unchanged** (legal) |

## 3. Change inventory (files to touch at implementation)

Grouped so each can be a reviewable commit.

**A. Packaging identity**
- `pyproject.toml` — `name = "warble"`; add `warble = "chirp.cli.app:main"` to
  `[project.scripts]` (keep `chirpcli`/`chirpc` as aliases); update
  `urls`/description.
- ~~`snap/snapcraft.yaml`~~ — **closed as removed (2026-07-28);** `snap/` deleted.
- ~~`flathub/`~~ — **closed as removed (2026-07-28);** `flathub/` deleted.

**B. User-facing strings & URLs**
- ~~`chirp/share/*.desktop`, `*.metainfo.xml`~~ — **closed as removed
  (2026-07-28);** the desktop entry, AppStream metainfo and icons are deleted.
- The 24 `chirpmyradio.com` references — repoint to the Warble project;
  retain exactly one as the CHIRP attribution link (§6).
- Help text / `--version` banner.

**C. Runtime version / naming seam**
- `chirp/__init__.py: CHIRP_VERSION` — keep the symbol (upstream code reads it),
  but source the displayed string from packaging metadata and append the CHIRP
  base, e.g. `Warble 0.1.0 (CHIRP-next base 2026-07)`.

**D. Brand assets**
- `docs/brand/` — app icon (done), plus generated PNGs (512/256/128/64/32/16).
  The wxPython window icon this once listed is moot as of 2026-07-28.

## 4. What we deliberately do NOT change

- The `chirp` import package and all module paths.
- `chirp/drivers/**`, `chirp/sources/**`, `chirp/services/**` internals.
- Any GPL/copyright header. Upstream authorship stays intact.

## 5. CLI back-compat strategy

Ship `warble` as the primary entry point, but **keep `chirpcli` and `chirpc`**
registered as aliases for at least one minor cycle so existing scripts and the
companion skill don't break. The skill (`skills/chirpcli/`) gets renamed to
`skills/warble/` with its invocations updated, and a one-line note that
`chirpcli` still works.

## 6. Attribution (required, GPL-3.0)

A fork may rename, but must preserve attribution:

- Keep every upstream copyright header verbatim.
- Add a top-level **`NOTICE`**: "Warble is a fork of CHIRP by Dan Smith (KK7DS)
  and contributors, GPL-3.0-only. 'CHIRP' names the upstream project for
  attribution only; this project is not endorsed by it."
- Surface the same line in `README` and `warble --version`. (The GUI About box
  is gone as of 2026-07-28.)
- Keep one link to `chirpmyradio.com` as the heritage credit.

## 7. Versioning

Already on setuptools-scm matching `v*` tags only (legacy `release_0_4_0` tags
ignored). Rebrand action: cut the first **`v0.1.0`** tag once the rename lands.
Record the upstream CHIRP snapshot the driver base tracks in `NOTICE` and the
version banner so provenance stays traceable across future upstream merges.

## 8. Rollout checklist

1. [ ] Confirm the name (still provisional) and lock the command.
2. [ ] **Availability check** (needs network — do before committing to the name):
       PyPI `warble`, the flathub app-id, and a domain/GitHub org.
3. [ ] Land brand assets (`docs/brand/`), export icon PNGs.
4. [ ] Packaging identity commit (§3A).
5. [ ] Strings/URLs commit (§3B) + `NOTICE`/README/About (§6).
6. [ ] Version seam commit (§3C).
7. [ ] Rename skill dir + update invocations (§5).
8. [ ] Tag `v0.1.0`.

## 9. Open items / risks

- **Name is provisional.** Everything here is find-and-replace-able if it
  changes; nothing structural depends on the string "Warble".
- **`warble` may be taken on PyPI** — verify (there is an unrelated legacy
  package history to check). Fallbacks: `warble-radio`, `warblecli`.
- App-id must be a namespace you control (the `io.github.campbell-r-e.*` form is
  always yours via GitHub).
