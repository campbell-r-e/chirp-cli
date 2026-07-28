# Spec: `chirpcli` — a full-featured CHIRP CLI for safe, location-aware radio programming

> **Note (2026-07-28): the wxPython GUI has since been removed.** This document is kept
> as the historical design record for the CLI and is deliberately not rewritten, so
> parts of it now describe a codebase that no longer exists. Specifically:
>
> - `chirp/wxui/` is deleted; see `specs/remove-gui-cli-only.md`. References below to
>   the GUI as a live component, and to `chirp/wxui/query_sources.py` as the
>   source of truth for the lat/lon/distance validators, are dangling. Those
>   validator rules now live in `chirp/services/query.py`'s module docstring.
> - `chirp/services/` was described as shared by the CLI and the GUI. It no longer has
>   a second frontend; it stays UI-agnostic because that is what keeps it testable
>   without a radio, not because another frontend is coming.
>
> Everything about the safety gate (`import_logic.import_mem`), the JSON envelope, and
> the query subsystem still holds.

## Context

**Why this exists.** The end goal is a **Claude skill** that can program an amateur/GMRS radio *safely* — pulling the right repeaters and presets for a user's *area* ("program my UV-5R for the Seattle area") and writing them to the radio without ever producing an out-of-band or malformed channel. CHIRP already has all the underlying machinery (drivers, a repeater-query subsystem, a validation gate), but its existing command-line tool can't drive that flow.

**What we found in the codebase:**

- **The GUI is already separated.** `chirp/`, `chirp/drivers/`, and `chirp/sources/` have **no wxPython dependency**; `wx` is confined to `chirp/wxui/`. "Separating the CLI from the GUI" is therefore not a refactor — the core is already a clean, importable library. We build a client on top of it.
- **An existing CLI exists but is unsuitable for a skill.** `chirpc` (`chirp/cli/main.py`) is a single flag-based argparse script: no subcommands, no structured (JSON) output, line-oriented prints, in-place file mutation, and — critically — it calls `set_memory()` **without validating first**. It has no repeater-query or CSV-import capability.
- **The safety gate already exists.** `chirp/import_logic.py:import_mem()` coerces a source channel toward a target radio's capabilities and then validates it against that radio's real band/mode/tone/duplex limits (`RadioFeatures.validate_memory`), raising `DestNotCompatible` on any violation. This is the single most important thing to route every hardware write through — and exactly what `chirpc` skips.
- **The location-query subsystem exists.** `chirp/sources/repeaterbook.py` fetches repeaters by `lat/lon/dist/state/country/bands/modes/service`. It's currently only wired into the GUI (`chirp/wxui/query_sources.py`); a CLI can drive `chirp.sources.*` directly.

**Intended outcome.** A new, JSON-first, subcommand-based CLI (`chirpcli`) that exposes CHIRP's core as safe, composable, machine-readable verbs, plus a thin Claude skill that orchestrates them into the "program my radio for my area" workflow.

---

## Key decisions (agreed shape)

| Decision | Choice | Why |
|---|---|---|
| **Architecture** | New entry point `chirpcli` with git-style subcommands; leave `chirpc` untouched | `chirpc`'s flag interface is documented (`README.chirpc`) and stable. A skill needs predictable JSON + a verb grammar. Rewriting breaks back-compat for no gain; a wrapper inherits its flaws. |
| **Deliverable** | CLI **and** Claude skill, phased (CLI first, skill second) | The skill is the goal; the CLI is its contract. |
| **Safety** | **Strict** and non-negotiable for hardware writes: validate every channel via `import_mem` → show diff → require `--confirm` → back up → write; refuse on any `DestNotCompatible` | Claude is driving a physical transmitter; an out-of-band channel is an FCC/legal problem, not just a bug. |
| **Output** | `--json` on every command; human-readable default; stable exit codes | The skill parses structured output and branches on exit codes. |
| **"Vision locations"** | Interpreted as *place → repeaters*. CLI accepts/validates `--lat/--lon/--state`; Claude supplies coordinates for a named place. No geocoding dependency baked into the CLI. | Keeps the CLI dependency-free; geocoding lives in the skill layer. |
| **v1 scope** | Repeater queries + Channel/CSV + Hardware I/O (the end-to-end "program my area" spine) | |
| **v1.1** | Radio settings (RadioSettings tree: squelch/display/power-save) | Independent surface; keeps v1 focused. |

*Open for confirmation:* the name `chirpcli`, and settings deferred to v1.1.

---

## Architecture

New code lives under `chirp/cli/` (currently `chirp/cli/__init__.py` is empty — greenfield). `chirpc` (`chirp/cli/main.py`) is **not** modified.

```
chirp/cli/
  app.py            # entry point: subcommand dispatch (argparse subparsers), --json/-v/--version
  output.py         # JSON envelope + human formatter; exit codes; error model
  radio_io.py       # open a radio from image path | serial port | csv; download/upload; auto-backup
  commands/
    radios.py       # list / detect
    download.py     # backup radio image over serial
    upload.py       # (thin) raw image upload  -> most users use `program`
    query.py        # repeaterbook (+ other sources) -> CSV channel list
    channels.py     # list / set / erase / merge / filter / validate / import-stock
    program.py      # the safe path: import_mem validate -> diff -> confirm -> backup -> write
    config.py       # (v1.1) settings get/set
```

**Entry point** — add to `setup.py` `console_scripts`:
```python
"chirpcli=chirp.cli.app:main",
```
`app.main()` calls `directory.import_drivers()` once (as `chirp/cli/main.py:29` already does), then dispatches.

**Reused core (no new radio logic):**
- Driver registry — `chirp/directory.py`: `import_drivers()`, `get_radio(id)`, `get_radio_by_image(path)`, `DRV_TO_RADIO`.
- Data model — `chirp/chirp_common.py`: `Memory`, `RadioFeatures.validate_memory()` (`:1087`), `CloneModeRadio`, `Memory.CSV_FORMAT` (`:398`).
- CSV container — `chirp/drivers/generic_csv.py:CSVRadio` (working channel-list format).
- Repeater source — `chirp/sources/repeaterbook.py:RepeaterBook.do_fetch(status, params)`; constants `COUNTRIES/STATES/MODES`; `base.QueryStatus`, `base.NetworkResultRadio`.
- **Safe import** — `chirp/import_logic.py:import_mem(dst, src_features, mem)` (`:245`).
- Stock presets — `chirp/stock_configs/*.csv` (drop-in generic-CSV files), located via `importlib.resources.files('chirp.stock_configs')`.
- Serial open — pattern from `chirp/cli/main.py:216` (`serial.Serial` / `serial.serial_for_url`).

---

## Command surface (v1)

### Discovery
```
chirpcli radios list [--vendor X] [--json]          # names from directory.DRV_TO_RADIO
chirpcli radios detect --port PORT [--json]         # identify a connected radio
```

### Backup / restore (hardware, clone-mode radios)
```
chirpcli download --radio MODEL --port PORT -o backup.img [--json]
chirpcli upload   IMAGE       --port PORT --confirm            # raw image restore (advanced)
```

### Query repeaters by location  → channel-list CSV
```
chirpcli query repeaterbook --state WA [--lat 47.61 --lon -122.33 --dist 40] \
        [--bands 2m,70cm] [--modes FM,DV] [--service gmrs] [--open-only] \
        -o area.csv [--json]
```
- Validators mirror the GUI (`chirp/wxui/query_sources.py`): lat −90..90, lon −180..180, dist 0..7000 km.
- `--bands` accepts friendly names (`2m`, `70cm`) → Hz limit tuples for the `bands` param.
- Emits a generic-CSV file + a JSON summary (count, distance range, modes).

### Channel-list editing (CSV as working format)
```
chirpcli channels list   FILE [--json]
chirpcli channels set    FILE --number N --freq .. --name .. --tone .. [...]
chirpcli channels erase  FILE --number N
chirpcli channels merge  base.(img|csv) add.csv [add2.csv ...] \
        [--stock "US NOAA Weather Alert"] [--start N] [--dedup] -o out.csv
chirpcli channels validate FILE --for MODEL [--json]   # dry validation vs a radio's features
chirpcli channels import-stock "US FRS and GMRS Channels" -o frs.csv
```
- `merge` renumbers/dedups and can pull stock presets by name.
- `validate --for MODEL` runs each channel through `import_mem` against MODEL's features and reports per-channel OK/Warning/Error **without touching hardware**.

### Program a radio (the safe path)
```
chirpcli program CURRENT.img PROPOSED.csv --port PORT --dry-run   # default: no write
chirpcli program CURRENT.img PROPOSED.csv --port PORT --confirm   # writes
```
Pipeline (strict safety). **Validation precedes the backup**, so a rejected channel list
never reaches the radio and never writes a backup file:

1. For each proposed channel, `import_logic.import_mem(dst_radio, csv_features, mem)` — coerces + validates against the target's band/mode/tone/duplex limits.
2. **Any `DestNotCompatible` → abort** with a structured per-channel report: exit `3`, nothing written, no backup taken.
3. Compute a **diff** (added/changed/unchanged) against the destination.
4. **Without `--confirm`, stop here** and return the dry-run payload. This is the default; `--dry-run` is the explicit form of it.
5. With `--confirm`: **back up** the destination image to a timestamped `.img` (unless `--no-backup`). A backup failure aborts before the first write — exit `4`.
6. Apply `set_memory()` for each planned channel, then `sync_out()` for a clone-mode hardware target — the serial port is opened only at this point — or `save_mmap()` back to the image for an offline write.

For a hardware write the destination is built from the supplied `current` image rather
than read from the live radio (clone-mode Baofengs reject a download immediately followed
by an upload in one session), so the backup is a copy of that image. It represents the
radio's current state only because the workflow downloads a fresh image immediately
before `program` — see `_open_destination` for the full reasoning.

---

## Safety model (why a skill can trust it)

- **No hardware write without `--confirm`.** `program`/`upload` default to dry-run/refuse.
- **Every channel passes the validation gate** (`import_mem` → `RadioFeatures.validate_memory`) — out-of-band TX/RX, unsupported mode/tone/duplex/step are hard errors. This is the FCC-safety property.
- **Backup before the first write** — taken after validation passes and after `--confirm`, so any change that reaches the radio is reversible.
- **Structured failure**: non-zero exit code + JSON `{status:"error", channel:N, reason:...}` the skill can act on.
- **Stable exit codes**: `0` ok · `2` usage · `3` validation failure · `4` hardware/serial error · `5` network/query error.

---

## Deliverable 2: the Claude skill (phase 2)

A `SKILL.md` + reference docs that document the CLI's JSON contract and encode workflows:
- **Backup** a connected radio.
- **Query area repeaters** — Claude turns a place name into `--lat/--lon/--state`, calls `query repeaterbook`.
- **Build + validate** a channel list (`merge` + stock presets + `channels validate --for MODEL`).
- **Program** with mandatory dry-run review, then `--confirm`.

The skill contains **no radio logic** — it only sequences `chirpcli` commands and reads their JSON/exit codes. All safety is enforced by the CLI.

---

## Implementation phases

1. **CLI skeleton** — `app.py`, `output.py` (JSON envelope + exit codes), `radios list/detect`, `download`. Establishes the output contract.
2. **Query** — `query repeaterbook` driving `sources.repeaterbook`, band-name mapping, validators. → CSV out.
3. **Channels** — `list/set/erase/merge/import-stock/validate` on generic-CSV; stock-config discovery.
4. **Program (safe path)** — `import_mem` integration, diff, auto-backup, `--dry-run`/`--confirm`, `sync_out`.
5. **Skill** — `SKILL.md` + workflows over the finished CLI.
6. **(v1.1)** — `config get/set` over the RadioSettings tree.

---

## Verification

- **Unit/offline (no hardware):**
  - `chirpcli radios list --json` — non-empty, matches `directory.DRV_TO_RADIO`.
  - `chirpcli channels validate` a hand-made CSV **against a strict radio** with a deliberately out-of-band channel → exit `3` + per-channel error. Against a compatible radio → exit `0`.
  - `chirpcli query repeaterbook --state WA --lat 47.6 --lon -122.3 --dist 40 -o out.csv` → valid generic-CSV that round-trips through `generic_csv.CSVRadio`.
  - `channels merge` with a stock preset → correct renumbering/dedup.
  - Follow existing test patterns in `tests/unit/`; add `tests/unit/test_cli_app.py`.
- **Hardware (manual, if a radio is available):** `download` → edit → `program --dry-run` (inspect diff) → `program --confirm` → re-`download` and confirm the channels match. Otherwise validated against `.img` fixtures.
- **Skill:** run each workflow end-to-end against an image fixture (no live radio) to confirm the JSON contract and exit codes drive the skill correctly.

---

## Repository & branch workflow

- Create branch **`plan`** from `master`.
- Commit **both** the spec and the implementation to that branch:
  - Spec markdown → `docs/chirpcli-spec.md` (this document, checked into the repo).
  - Implementation → `chirp/cli/` + the `chirpcli` entry point in `setup.py` + tests under `tests/unit/`.
- No push / PR unless you ask — work stays local on the `plan` branch.

## Out of scope (v1)

- RadioReference/DMR-MARC/European sources (paid or region-specific) — architecture leaves room to add them as `query <source>` subcommands later.
- Banks/mappings editing, D-STAR call lists.
- Rewriting or deprecating `chirpc`.
