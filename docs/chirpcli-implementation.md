# `chirpcli` Implementation Guide

Companion to `docs/chirpcli-spec.md`. This is the file-by-file, code-level build
guide for the new JSON-first CLI. It assumes the spec's decisions:

- New entry point `chirpcli`, subcommand grammar, `--json` everywhere.
- `chirpc` (`chirp/cli/main.py`) is **not** touched.
- Strict safety: every hardware write routes through `import_logic.import_mem`.
- Reuse core (`chirp.directory`, `chirp.chirp_common`, `chirp.sources.*`,
  `chirp.import_logic`, `chirp.drivers.generic_csv`) — **no new radio logic**.

Target: Python 3.10–3.12, wx-free. No new third-party dependencies
(`pyserial`, `requests`, `lark` etc. are already required).

---

## 0. File layout & build order

```
chirp/cli/
  app.py                # NEW  entry point + argparse subcommand dispatch
  output.py             # NEW  JSON envelope, human formatter, exit codes, CliError
  bandmap.py            # NEW  friendly band names -> Hz limit tuples
  radio_io.py           # NEW  open radio from image/serial/csv; download/backup helpers
  commands/
    __init__.py         # NEW  empty
    radios.py           # NEW  radios list / detect
    download.py         # NEW  download (backup)
    upload.py           # NEW  raw image upload (advanced)
    query.py            # NEW  query repeaterbook -> CSV
    channels.py         # NEW  list/set/erase/merge/validate/import-stock
    program.py          # NEW  safe program path
docs/
  chirpcli-spec.md      # the approved spec (checked in)
  chirpcli-implementation.md   # this file
setup.py                # EDIT add console_scripts entry
tests/unit/
  test_cli_output.py    # NEW
  test_cli_channels.py  # NEW
  test_cli_program.py   # NEW
  test_cli_query.py     # NEW (mock network)
```

Build in the spec's phase order: **1** app+output+radios+download,
**2** query, **3** channels, **4** program, **5** skill (separate deliverable).
Each phase is independently testable offline.

---

## 1. `output.py` — the machine contract

Everything the skill relies on lives here. Get this right first.

### JSON envelope

Every command, in `--json` mode, prints exactly one JSON object to stdout:

```json
{ "status": "ok",    "command": "channels.validate", "data": { ... } }
{ "status": "error", "command": "program",           "error": { "code": "validation",
    "message": "...", "details": [ { "number": 5, "reason": "Frequency out of range" } ] } }
```

- `status` ∈ `{"ok","error"}`.
- `command` — dotted subcommand path, for the skill's logging.
- `data` — command-specific payload (present on ok).
- `error.code` — one of the stable codes below; `error.details` — optional list.

Human (non-`--json`) mode prints readable text to stdout and errors to stderr.

### Exit codes (stable — the skill branches on these)

```python
EXIT_OK        = 0
EXIT_USAGE     = 2   # bad args (argparse also uses 2)
EXIT_VALIDATION= 3   # a channel failed the safety gate
EXIT_HARDWARE  = 4   # serial / radio I/O error
EXIT_NETWORK   = 5   # query/source failure
EXIT_NOTFOUND  = 6   # unknown radio model, missing file, unknown stock config
```

### Sketch

```python
import json, sys, dataclasses

EXIT_OK, EXIT_USAGE, EXIT_VALIDATION = 0, 2, 3
EXIT_HARDWARE, EXIT_NETWORK, EXIT_NOTFOUND = 4, 5, 6

class CliError(Exception):
    """Raised anywhere in a command; caught by app.main and rendered."""
    def __init__(self, message, code="error", exit_code=1, details=None):
        super().__init__(message)
        self.message, self.code = message, code
        self.exit_code, self.details = exit_code, details or []

class Emitter:
    def __init__(self, command, as_json):
        self.command, self.as_json = command, as_json
    def ok(self, data=None, human=None):
        if self.as_json:
            print(json.dumps({"status": "ok", "command": self.command,
                              "data": data or {}}))
        elif human is not None:
            print(human)
        return EXIT_OK
    def fail(self, err: CliError):
        if self.as_json:
            print(json.dumps({"status": "error", "command": self.command,
                              "error": {"code": err.code, "message": err.message,
                                        "details": err.details}}))
        else:
            print("error: %s" % err.message, file=sys.stderr)
            for d in err.details:
                print("  - %s" % d, file=sys.stderr)
        return err.exit_code
```

Keep `Emitter` dumb: commands build `data` dicts and return them; `app.main`
owns printing + exit. This makes commands unit-testable without capturing stdout.

---

## 2. `app.py` — dispatch

Mirror `chirp/cli/main.py:27-29`: stub the translation global and import drivers
once, at module import.

```python
import argparse, logging, sys
sys.modules['builtins']._ = lambda x: x          # same shim as main.py:27
from chirp import logger, directory
from chirp.cli import output
from chirp.cli.commands import (radios, download, upload, query,
                                channels, program)

directory.import_drivers()                        # same as main.py:29

def build_parser():
    p = argparse.ArgumentParser(prog="chirpcli")
    logger.add_version_argument(p)
    p.add_argument("--json", action="store_true",
                   help="Emit a single JSON object on stdout")
    logger.add_arguments(p)                        # -q/-v/log-file, like main.py
    sub = p.add_subparsers(dest="command", required=True)
    radios.register(sub)      # each module adds its subparser(s) + sets func=<handler>
    download.register(sub)
    upload.register(sub)
    query.register(sub)
    channels.register(sub)
    program.register(sub)
    return p

def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    logger.handle_options(args)                    # honor -q/-v like chirpc
    emit = output.Emitter(getattr(args, "command_path", args.command), args.json)
    try:
        data = args.func(args)                      # handler returns a dict (or None)
        return emit.ok(data)
    except output.CliError as e:
        return emit.fail(e)
    except Exception as e:                          # never leak a traceback to the skill
        logging.getLogger("chirpcli").exception("unhandled")
        return emit.fail(output.CliError(str(e), code="internal", exit_code=1))

if __name__ == "__main__":
    sys.exit(main())
```

**Registration pattern** each command module implements:

```python
def register(sub):
    p = sub.add_parser("radios")
    ps = p.add_subparsers(dest="subcommand", required=True)
    lp = ps.add_parser("list"); lp.add_argument("--vendor")
    lp.set_defaults(func=cmd_list, command_path="radios.list")
    dp = ps.add_parser("detect"); dp.add_argument("--port", required=True)
    dp.set_defaults(func=cmd_detect, command_path="radios.detect")
```

Each handler has signature `def cmd_x(args) -> dict | None` and raises
`CliError` on failure. Never call `sys.exit` inside a handler (that's the whole
difference from `chirpc`, which exits everywhere).

**setup.py edit** — add to `console_scripts` (`setup.py:22-26`):

```python
"chirpcli=chirp.cli.app:main",
```

---

## 3. `bandmap.py` — friendly bands

`query` and validation want `--bands 2m,70cm`. RepeaterBook's `bands` param is a
list of `(lo_hz, hi_hz)` tuples. Provide a small static map plus a parser.
(The GUI derives these from `bandplan.BandPlans`; a static amateur/GMRS map keeps
the CLI dependency-light. Revisit if we need full band-plan fidelity.)

```python
BANDS = {
    "10m":  (28_000_000,  29_700_000),
    "6m":   (50_000_000,  54_000_000),
    "2m":   (144_000_000, 148_000_000),
    "1.25m":(222_000_000, 225_000_000),
    "70cm": (420_000_000, 450_000_000),
    "33cm": (902_000_000, 928_000_000),
    "23cm": (1_240_000_000, 1_300_000_000),
    "gmrs": (462_000_000, 468_000_000),
}
def parse_bands(spec: str | None):
    if not spec: return []
    out = []
    for name in (s.strip().lower() for s in spec.split(",") if s.strip()):
        if name not in BANDS:
            raise CliError("unknown band %r (known: %s)" %
                           (name, ", ".join(BANDS)), code="usage",
                           exit_code=EXIT_USAGE)
        out.append(BANDS[name])
    return out
```

---

## 4. `radio_io.py` — open radios & backups

Central place to turn CLI inputs into radio objects, reusing the exact serial
pattern from `chirp/cli/main.py:216-233`.

```python
import os, serial
from chirp import directory, chirp_common
from chirp.cli.output import CliError, EXIT_NOTFOUND, EXIT_HARDWARE

def resolve_radio_class(model):
    try:
        return directory.get_radio(model)          # directory.py:141
    except Exception:
        raise CliError("unknown radio model %r (see `chirpcli radios list`)"
                       % model, code="not_found", exit_code=EXIT_NOTFOUND)

def open_serial(port, baud):
    try:
        if "://" in port:
            s = serial.serial_for_url(port, do_not_open=True); s.timeout = 0.5; s.open()
        else:
            s = serial.Serial(port=port, timeout=0.5)
        return s
    except Exception as e:
        raise CliError("cannot open serial port %r: %s" % (port, e),
                       code="hardware", exit_code=EXIT_HARDWARE)

def radio_from_image(path):
    if not os.path.exists(path):
        raise CliError("image file %r does not exist" % path,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    return directory.get_radio_by_image(path)       # directory.py:170 (auto-detect)

def radio_from_csv(path):
    from chirp.drivers import generic_csv
    return generic_csv.CSVRadio(path)               # loads if file exists

def download_image(model, port, dest_path, status_fn=None):
    rclass = resolve_radio_class(model)
    if not issubclass(rclass, chirp_common.CloneModeRadio):
        raise CliError("%s is not a clone-mode radio" % model,
                       code="hardware", exit_code=EXIT_HARDWARE)
    radio = rclass(open_serial(port, rclass.BAUD_RATE))
    if status_fn: radio.status_fn = status_fn       # progress via chirp_common.Status
    try:
        radio.sync_in()                             # main.py:382
        radio.save_mmap(dest_path)                  # writes .img + metadata
    except Exception as e:
        raise CliError("download failed: %s" % e, code="hardware",
                       exit_code=EXIT_HARDWARE)
    return radio
```

`status_fn` receives a `chirp_common.Status` object (has `.cur`, `.max`, `.msg`);
in human mode print a one-line progress bar, in JSON mode swallow it (final
summary only). See `chirp/drivers/h777.py:do_download` for how drivers emit it.

**Auto-backup helper** used by `program`:

```python
import datetime  # NOTE: pass timestamp in; do not rely on it in workflow scripts
def backup_name(model, when_iso):
    safe = model.replace("/", "_").replace(" ", "_")
    return "chirpcli-backup-%s-%s.img" % (safe, when_iso.replace(":", ""))
```

---

## 5. Commands — phase 1

### `commands/radios.py`

```python
def cmd_list(args):
    names = sorted(directory.DRV_TO_RADIO.keys())   # directory.py:32 equivalent
    if args.vendor:
        v = args.vendor.lower()
        names = [n for n in names if n.lower().startswith(v)]
    return {"radios": names, "count": len(names)}

def cmd_detect(args):
    # Icom-style id, mirroring main.py:201-205, generalized where possible.
    from chirp import detect
    s = radio_io.open_serial(args.port, 9600)
    try:
        md = detect.detect_icom_radio(s)   # confirm exact call signature vs main.py:203
    except Exception as e:
        raise CliError("could not detect radio: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    return {"model": md.MODEL, "vendor": getattr(md, "VENDOR", None)}
```

> `detect.detect_icom_radio` in `main.py:203` is passed `options.serial` (a port
> string), and it opens its own port. Verify against `chirp/detect.py` before
> finalizing whether to pass a port string or an open handle; keep whichever the
> module actually expects. Detection beyond Icom is a known limitation — document
> it in `--help`.

### `commands/download.py`

```python
def cmd_download(args):
    radio = radio_io.download_image(args.radio, args.port, args.output,
                                    status_fn=_maybe_progress(args))
    rf = radio.get_features()
    return {"model": args.radio, "output": args.output,
            "memory_bounds": list(rf.memory_bounds)}
```

Args: `--radio` (required), `--port` (required), `-o/--output` (required).

---

## 6. `commands/query.py` — phase 2

Drive `sources.repeaterbook` directly (the GUI's `QueryThread` does exactly this,
minus wx). Harvest `Memory` objects into a `generic_csv.CSVRadio` and save.

```python
from chirp.sources import base, repeaterbook
from chirp.drivers import generic_csv
from chirp.cli import bandmap

def cmd_repeaterbook(args):
    _validate_geo(args)                       # lat -90..90, lon -180..180, dist 0..7000
    radio = repeaterbook.RepeaterBook()
    params = {
        "country": args.country, "state": args.state,
        "lat": args.lat, "lon": args.lon, "dist": args.dist,
        "filter": args.filter or "",
        "bands": bandmap.parse_bands(args.bands),
        "modes": [m.strip().upper() for m in (args.modes or "").split(",") if m.strip()]
                 or repeaterbook.MODES,
        "service": "gmrs" if args.service == "gmrs" else "",
        "service_display": args.service or "Amateur",
        "fmconv": args.fm_convert, "openonly": args.open_only,
        "cached": bool(args.lat and args.lon and args.dist),
    }
    status = base.QueryStatus()               # or a subclass that records progress
    try:
        radio.do_fetch(status, dict(params))  # do_fetch pops keys -> pass a copy
    except Exception as e:
        raise CliError("repeaterbook query failed: %s" % e,
                       code="network", exit_code=EXIT_NETWORK)

    lo, hi = radio.get_features().memory_bounds
    out = generic_csv.CSVRadio(None)
    count = 0
    for i in range(lo, hi + 1):
        mem = radio.get_memory(i)
        if mem.empty: continue
        mem.number = count
        out.set_memory(mem)                   # generic_csv coerces/stores
        count += 1
    out.save(args.output)                     # writes CHIRP generic-CSV
    return {"output": args.output, "count": count,
            "state": args.state, "modes": params["modes"]}
```

Args: `--state` (required for US/CA/MX proximity), `--country` (default
`United States`), `--lat`, `--lon`, `--dist` (km), `--bands`, `--modes`,
`--service {amateur,gmrs}`, `--open-only`, `--fm-convert`, `-o/--output`
(required).

Validation helper mirrors `chirp/wxui/query_sources.py` validators
(lat ±90, lon ±180, dist 0–7000). Raise `CliError(..., code="usage",
exit_code=EXIT_USAGE)` on bad geo. Validate `--state` against
`repeaterbook.STATES[country]` and `--country` against `repeaterbook.COUNTRIES`;
unknown → `EXIT_NOTFOUND`.

> Network note: RepeaterBook downloads a per-state `.xz` DB from
> `data.chirpmyradio.com` and caches it (30-day TTL). Tests must mock this — see
> §9. Empty state DB is not an error; return `count: 0`.

---

## 7. `commands/channels.py` — phase 3

Working format is CHIRP generic-CSV; `generic_csv.CSVRadio` is the container.
Column contract = `chirp_common.Memory.CSV_FORMAT` (21 cols) — never hand-format
CSV; go through `CSVRadio.save()` / `Memory.to_csv()`.

### `list`
```python
def cmd_list(args):
    radio = radio_io.radio_from_csv(args.file)   # or radio_from_image for .img
    lo, hi = radio.get_features().memory_bounds
    mems = []
    for i in range(lo, hi + 1):
        m = radio.get_memory(i)
        if m.empty: continue
        mems.append(_mem_to_dict(m))             # freq, name, tone, mode, duplex...
    return {"file": args.file, "count": len(mems), "channels": mems}
```

`_mem_to_dict` should expose the human-relevant fields (number, name,
`freq` in Hz, `duplex`, `offset`, `tmode`, `rtone`, `ctone`, `dtcs`, `mode`,
`tuning_step`, `comment`). Reuse `Memory.to_csv()` order if you want a flat row.

### `set` / `erase`
Load `CSVRadio(file)`, `get_memory(n)` (or fresh `Memory()` if empty), apply the
provided fields (`--freq`, `--name`, `--tone`, `--mode`, `--duplex`, `--offset`,
`--ctone`, `--tmode`...), `set_memory(mem)`, `radio.save(file)`. `Memory.__setattr__`
already validates tones/modes/etc., so catch `ValueError` → `EXIT_VALIDATION`.
`erase`: `radio.erase_memory(n); radio.save(file)`.

### `import-stock`
```python
from importlib.resources import files
def cmd_import_stock(args):
    src = _find_stock(args.name)                 # match *.csv under chirp.stock_configs
    if src is None:
        raise CliError("unknown stock config %r" % args.name,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    radio = generic_csv.CSVRadio(None)
    radio.load(src)                              # stock files ARE generic-CSV
    radio.save(args.output)
    return {"output": args.output, "stock": args.name,
            "count": _count(radio)}

def _find_stock(name):
    root = files("chirp.stock_configs")
    want = name.lower().removesuffix(".csv")
    for entry in root.iterdir():
        if entry.name.lower().removesuffix(".csv") == want:
            return str(entry)
    return None
def cmd_list_stock(args):                        # `channels list-stock`
    return {"stock": sorted(e.name[:-4] for e in
            files("chirp.stock_configs").iterdir() if e.name.endswith(".csv"))}
```

### `merge`
Read base (`.img` via `radio_from_image` or `.csv`), then each additional CSV and
any `--stock NAME`, appending memories into one `CSVRadio`, renumbering from
`--start` (default: after base's highest), optional `--dedup` on
`(freq, tmode, rtone, mode)`. Save to `-o`.

```python
def cmd_merge(args):
    out = generic_csv.CSVRadio(None)
    n = 0
    def append_from(radio):
        nonlocal n
        lo, hi = radio.get_features().memory_bounds
        for i in range(lo, hi + 1):
            m = radio.get_memory(i)
            if m.empty: continue
            if args.dedup and _seen(m): continue
            m.number = n; out.set_memory(m); n += 1
    append_from(_open_any(args.base))
    for extra in args.add: append_from(radio_io.radio_from_csv(extra))
    for stock in (args.stock or []):
        r = generic_csv.CSVRadio(None); r.load(_find_stock(stock)); append_from(r)
    out.save(args.output)
    return {"output": args.output, "count": n}
```

### `validate --for MODEL` (the offline safety preview)
This is the same gate `program` uses, minus hardware. Run each channel through
`import_mem` against a fresh instance of MODEL and collect results.

```python
from chirp import import_logic
def cmd_validate(args):
    dst = radio_io.resolve_radio_class(args.for_model)()   # fresh, no serial/img
    src = radio_io.radio_from_csv(args.file)
    srf = src.get_features()
    lo, hi = srf.memory_bounds
    results, errors_ = [], 0
    for i in range(lo, hi + 1):
        m = src.get_memory(i)
        if m.empty: continue
        try:
            import_logic.import_mem(dst, srf, m)
            results.append({"number": m.number, "ok": True})
        except import_logic.DestNotCompatible as e:
            errors_ += 1
            results.append({"number": m.number, "ok": False, "reason": str(e)})
    data = {"for": args.for_model, "total": len(results),
            "errors": errors_, "channels": results}
    if errors_:
        raise CliError("%d channel(s) incompatible with %s" % (errors_, args.for_model),
                       code="validation", exit_code=EXIT_VALIDATION, details=data["channels"])
    return data
```

> Instantiating a driver class with no argument: most `CloneModeRadio`/CSV classes
> accept `None`/no pipe and build an empty image. Confirm per-class; for
> validation we only need `get_features()` + `validate_memory()`, which don't need
> live hardware. If some driver requires an image, fall back to
> `rclass(None)` and guard with try/except → `EXIT_HARDWARE`.

---

## 8. `commands/program.py` — phase 4 (the safe path)

The heart of the safety model. Never write without `--confirm`; always able to
back up; never write a channel that fails `import_mem`.

```python
from chirp import import_logic, chirp_common
def cmd_program(args):
    # 1. Load proposed channel list (CSV) and the destination radio.
    proposed = radio_io.radio_from_csv(args.proposed)
    prf = proposed.get_features()

    if args.port:
        rclass = radio_io.resolve_radio_class(args.radio)   # --radio required w/ --port
        dst = rclass(radio_io.open_serial(args.port, rclass.BAUD_RATE))
        if isinstance(dst, chirp_common.CloneModeRadio):
            dst.sync_in()                                   # need current image first
    else:
        dst = radio_io.radio_from_image(args.current)       # offline dry-run vs image

    # 2. Validate + build the write set through the safety gate.
    plan, failures = [], []
    lo, hi = prf.memory_bounds
    for i in range(lo, hi + 1):
        m = proposed.get_memory(i)
        if m.empty: continue
        try:
            dmem = import_logic.import_mem(dst, prf, m)     # coerce + validate
            plan.append(dmem)
        except import_logic.DestNotCompatible as e:
            failures.append({"number": m.number, "reason": str(e)})

    if failures:                                            # abort — nothing written
        raise CliError("%d channel(s) rejected by %s" % (len(failures), args.radio or "image"),
                       code="validation", exit_code=EXIT_VALIDATION, details=failures)

    # 3. Diff vs current.
    diff = _diff(dst, plan)          # {"added":[...], "changed":[...], "removed":[...]}

    if args.dry_run or not args.confirm:
        return {"dry_run": True, "would_write": len(plan), "diff": diff,
                "note": "re-run with --confirm to write"}

    # 4. Auto-backup (unless --no-backup or writing from a just-downloaded image).
    backup = None
    if args.port and not args.no_backup:
        backup = args.backup or radio_io.backup_name(args.radio, args.when or "now")
        dst.save_mmap(backup)                               # snapshot current state

    # 5. Write.
    try:
        for dmem in plan:
            dst.set_memory(dmem)
        if isinstance(dst, chirp_common.CloneModeRadio) and args.port:
            dst.sync_out()                                  # push whole image
    except Exception as e:
        raise CliError("write failed: %s" % e, code="hardware", exit_code=EXIT_HARDWARE)

    return {"written": len(plan), "backup": backup, "diff": diff}
```

Args: `current` (positional image, for offline dry-run), `proposed` (positional
CSV), `--radio MODEL` + `--port PORT` (hardware write), `--dry-run` (default
behavior), `--confirm` (required to write), `--no-backup`, `--backup PATH`,
`--when ISO8601` (timestamp for the backup filename — passed in, not read from
the clock, so workflow runs are reproducible).

`_diff(dst, plan)` compares each planned memory number's current value on `dst`
vs the new one; classify added (current empty), changed (differs), unchanged
(skip). Use `Memory.debug_diff` or compare the `to_csv()` rows.

**Safety invariants to unit-test:**
1. No `--confirm` ⇒ `set_memory`/`sync_out` never called.
2. Any `DestNotCompatible` ⇒ exit 3, nothing written, `set_memory` never called.
3. `--confirm` with a hardware port ⇒ a backup file exists before the first write
   (unless `--no-backup`).

---

## 9. Testing (`tests/unit/`)

Follow existing patterns in `tests/unit/`. No hardware, no live network.

- **`test_cli_output.py`** — envelope shape for ok/error; each exit-code constant
  maps to the intended `CliError`.
- **`test_cli_channels.py`**
  - Build a CSV via `channels set`, read back via `channels list` — round-trips.
  - `validate --for <strict-model>` with an in-band channel → exit 0; with a
    deliberately out-of-band frequency → exit 3 + a `details` entry naming the
    channel. Pick a model with tight `valid_bands` (e.g. a GMRS-only or 2m-only
    driver) so the band gate actually fires.
  - `merge` base + stock preset → correct total, renumbered 0..N, `--dedup` drops
    duplicates.
  - `import-stock "US NOAA Weather Alert"` → non-empty CSV that reloads.
- **`test_cli_program.py`** — use a `.img` fixture as `current`, a CSV as
  `proposed`, `--dry-run` (no port): asserts the three safety invariants above by
  monkeypatching `set_memory`/`sync_out` to record calls.
- **`test_cli_query.py`** — monkeypatch `repeaterbook.RepeaterBook.do_fetch` to
  populate `_memories` from a fixture; assert the output CSV round-trips and the
  JSON summary counts match. Never hit the network in CI.

Run: `pytest tests/unit/test_cli_*.py`. Also add to the existing `tox` `unit`
env. Style: the repo lints with `tools/cpep8.py` + flake8 + mypy (<2.0) — keep
lines ≤79 cols and type-annotate public functions to match the `[tool.mypy]` config in `pyproject.toml`.

---

## 10. Known verification gaps / confirm-before-final

Small things to confirm against the source while coding (flagged rather than
assumed):

1. `detect.detect_icom_radio` — port string vs open handle (`main.py:203`).
2. Instantiating a driver class with no serial/image for `validate`/`program`
   dry-run — confirm each class tolerates `rclass(None)`; guard otherwise.
3. RepeaterBook `params` keys — cross-check the live `do_fetch` signature in
   `chirp/sources/repeaterbook.py` against the set in §6 (`country/state/lat/lon/
   dist/filter/bands/modes/service/service_display/fmconv/openonly/cached`).
4. `generic_csv.CSVRadio(None)` empty construction + `.set_memory` numbering
   semantics (it grows a list; ensure sequential numbering from 0).
5. Progress `status_fn` object shape (`chirp_common.Status`) — fields for the
   human progress line.

---

## 11. Phase 5 — the Claude skill (separate deliverable)

Once the CLI is green, add `SKILL.md` + reference docs that sequence:
`radios detect` → `download` (backup) → `query repeaterbook` (Claude supplies
lat/lon/state for the named place) → `channels merge`/`import-stock` →
`channels validate --for MODEL` → `program --dry-run` (Claude reviews the diff) →
`program --confirm`. The skill carries **no** radio logic and relies entirely on
the JSON envelope + exit codes defined in §1.
```
