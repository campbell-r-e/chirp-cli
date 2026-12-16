# warble — command & contract reference

Complete surface of the `warble` CLI. All examples assume `--json` right
after the program name. Invoke as `warble` (installed console script) or
`python -m chirp.cli.app`.

## Output envelope

Every `--json` command prints **exactly one** JSON object on stdout:

```json
{ "status": "ok",    "command": "channels.validate", "data": { ... } }
{ "status": "error", "command": "program",
  "error": { "code": "validation", "message": "...",
             "details": [ { "number": 5, "reason": "Frequency out of range" } ] } }
```

- `command` is the dotted subcommand path.
- On success, payload is in `data`.
- On failure, `error.code` ∈ `{usage, validation, hardware, network,
  not_found, internal}` and `error.details` is an optional list.
- In human (non-`--json`) mode, results print as text on stdout and errors on
  stderr.

## Exit codes (stable — branch on these)

| Code | Constant | Meaning |
|------|----------|---------|
| 0 | EXIT_OK | success |
| 2 | EXIT_USAGE | bad arguments (argparse also uses 2) |
| 3 | EXIT_VALIDATION | a channel failed the safety gate, or `config set` rejected a value |
| 4 | EXIT_HARDWARE | serial / radio I/O error, or saving an image/backup file failed |
| 5 | EXIT_NETWORK | query / source failure |
| 6 | EXIT_NOTFOUND | unknown model, missing file, unknown stock config |

## Global options

`--json` · `-q/--quiet` · `-v/--verbose` · `--log FILE` · `--log-level LEVEL`
· `--version`

`warble --version`, and `warble` with no command, also print the warble bird
first, but only on a real terminal, never with `--json` or when stdout is a
pipe. `warble` with no command prints the help and exits 2.

---

## banner

```
warble banner
```

Prints the warble bird as ASCII art, in color on a terminal that allows it
(not under `NO_COLOR` or `TERM=dumb`). With `--json`, `data.banner` holds the
plain art. Writes nothing and needs no radio.

---

## radios

**`radios list [--vendor PREFIX]`** — supported models.
`data`: `{ "radios": [...], "count": N }`. `--vendor` filters by
case-insensitive prefix (matches the model id, e.g. `Baofeng`, `Icom`).

**`radios detect --radio FAMILY --port PORT`** — resolve the exact variant of a
connected radio *within a driver family*. There is no global "what radio is
this" probe: you name a candidate family and its driver talks to the radio.
`data`: `{ "model", "class", "vendor", "model_name" }`. Not all drivers
support serial detection (exit 4 if not).

## download

**`download --radio MODEL --port PORT -o OUT.img`** — clone the radio's image
to a file (a backup). Refuses (exit 2) to overwrite an existing `OUT.img`. `data`: `{ "model", "output", "memory_bounds": [lo,hi] }`.
Exit 4 on serial errors; exit 6 for an unknown model.

## upload (advanced)

**`upload --radio MODEL --port PORT -i IMG [--confirm]`** — push a whole raw
`.img` to the radio, **bypassing the per-channel safety gate**. Prefer
`program` for channel edits; use `upload` only to restore a known-good backup.
Dry-run without `--confirm`. The image is loaded and checked against `--radio`
before the port is opened; a mismatched image is refused (exit 2).

## query repeaterbook

**`query repeaterbook --state ST [--country C] [--lat --lon --dist] [--bands]
[--modes] [--service {amateur,gmrs}] [--filter] [--open-only] [--fm-convert]
-o OUT.csv`**

Fetches RepeaterBook listings into a generic-CSV file. `--state` is required.
`--lat/--lon/--dist` (km) drive the proximity sort/filter. `--bands` takes
friendly names: `10m,6m,2m,1.25m,70cm,33cm,23cm,gmrs`. `--modes` e.g.
`FM,DMR,DV,DN`.

`data`: `{ "output", "count", "skipped", "skipped_channels": [...],
"country", "state", "service", "modes" }`.

- `skipped` counts memories that can't be stored in plain CSV (D-STAR / DV
  serialize to a legacy layout that won't reload); they are reported, never
  silently dropped.
- Geo out of range → exit 2. Unknown country/state → exit 6. Network failure →
  exit 5. An empty state DB is **not** an error (`count: 0`).
- First run downloads a per-state DB (cached ~30 days).

## channels

Working format is the generic channel CSV. All writes go through the CSV container.

**`channels list FILE`** — FILE is a `.csv` or `.img`. `data`:
`{ "file", "count", "channels": [ {number, name, freq, duplex, offset, tmode,
rtone, ctone, dtcs, dtcs_polarity, rx_dtcs, cross_mode, mode, tuning_step,
skip, comment}, ... ] }`. `freq`/`offset` are in **Hz**.

**`channels set FILE --number N [fields]`** — create/update a channel (FILE is
created if missing). Fields: `--name`, `--freq 146.520`, `--mode FM`,
`--duplex {+,-,''}`, `--offset 0.600`, `--tmode {'',Tone,TSQL,DTCS,Cross}`,
`--rtone`, `--ctone`, `--dtcs`, `--dtcs-polarity {NN,NR,RN,RR}`,
`--tuning-step`, `--comment`. `--freq`/`--offset` accept MHz strings. Invalid values → exit 3.

**`channels erase FILE --number N`** — clear a channel.

**`channels merge BASE [--add CSV]... [--stock NAME]... [--dedup] -o OUT.csv`**
— concatenate BASE (`.csv`/`.img`) + extra CSVs + stock presets, renumbered
from 0. `--dedup` drops duplicate `(freq, tmode, rtone, mode)`. `data`:
`{ "output", "count", "deduped" }`. Unknown stock → exit 6.

**`channels validate FILE --for MODEL`** — the offline safety preview. Runs
every channel through the same `import_mem` gate `program` uses, minus
hardware. `data`: `{ "for", "total", "errors", "channels": [{number, ok,
reason?}] }`. Any incompatible channel → **exit 3** with `error.details`
listing each rejected channel and reason.

**`channels import-stock --name NAME -o OUT.csv`** — copy a bundled stock
config to a CSV. `data`: `{ "output", "stock", "count" }`. Unknown → exit 6.

**`channels list-stock`** — names of bundled presets. `data`:
`{ "stock": [...], "count" }`.

## program (safe write path)

**`program CURRENT PROPOSED [--radio MODEL --port PORT] [--dry-run]
[--confirm] [--no-backup [--i-understand-no-restore]] [--backup PATH] [--when ISO8601]`**

- `CURRENT` — a radio `.img` (offline dry-run / offline write target).
- `PROPOSED` — the channel list CSV to program.
- With `--radio MODEL --port PORT`: hardware write. The radio is **not** read;
  `CURRENT` is the base image, and on `--confirm` only `sync_out()` runs. The
  radio must be a clone-mode radio and `CURRENT` must be an image of that model.
- Without `--port`: offline; dry-run against `CURRENT`, or (on `--confirm`)
  writes the changes back into the `CURRENT` image file.

Behavior:
1. Every proposed channel passes through `import_mem`. **Any** incompatible
   channel aborts the whole run at **exit 3** with `error.details`; nothing is
   written.
2. Dry-run is the default. Without `--confirm`, returns
   `{ "dry_run": true, "would_write", "diff", "note" }`.
3. `diff` = `{ "added": [nums], "changed": [nums], "unchanged": [nums],
   "removed": [], "unreadable": [nums] }`. `unreadable` lists slots the
   destination could not read; they are never counted as `added`. `program` only writes the proposed channels; it never
   silently erases others (`removed` is always empty).
4. On `--confirm`: backs up the destination's current state (`save_mmap`)
   **before** the first write, unless `--no-backup`. The backup is a copy of the
   `CURRENT` image you supplied, **not a fresh read of the radio**. `--backup
   PATH` sets the filename; the default name carries the current UTC time, and
   `--when` overrides it for reproducible runs. An existing backup file is never
   overwritten (exit 2). A hardware write (`--port`) with `--no-backup` is
   refused at exit 2 (no restore point) unless `--i-understand-no-restore` is
   also given; offline image writes are unaffected. Returns `{ "written", "backup", "backup_source":
   "input_image", "backup_note", "diff" }`.

Exit 3 = a rejected channel · exit 4 = serial/write failure · exit 6 = unknown
model.

## bootscreen

Upload a custom startup image on radios that support it (the Baofeng 5RM /
K5-Plus / UV-5RM Plus / AR-5RM family, 160×128 display). Reuses the driver's
own converter, which **auto-scales any image** to the display size — you never
resize it yourself.

**`bootscreen info --radio MODEL`** — is boot-screen upload supported?
`data`: `{ "radio", "boot_screen": true|false, "target_size": {width,height},
"formats": ["bmp","png","jpg"] }`. Unsupported models return
`boot_screen: false` (not an error).

**`bootscreen upload --radio MODEL --port PORT --image PATH [--confirm]`** —
upload a boot-screen image.
- The image (`.bmp` / `.png` / `.jpg`) is auto-scaled to the display size and
  packed to RGB565.
- **Dry-run is the default**: it converts + validates the image *offline*
  (opens no serial port) and returns `{ "radio", "image", "target_size",
  "bytes", "dry_run": true, "note" }`. Use this to confirm the image is valid
  and how it will be scaled before writing.
- With `--confirm`: opens the port and writes the boot logo (channels are not
  touched). Returns `{ ..., "uploaded": true }`.
- Unsupported model or missing image → exit 6. A bad/unreadable image → exit 2.
  Serial/write failure → exit 4.

> `.bmp` (24-bit), `.png`, and `.jpg` all work; Pillow is a required
> dependency, so image scaling/decoding is always available.

## config

Read and edit a radio's **settings tree** (squelch, beep, timeout, display
options, etc.) on a saved image. `config` works on an `.img` file, not a live
radio: `download` first, edit here, then `upload` the image (or re-`download`
to verify). Reuses the driver's own `get_settings`/`set_settings`.

**`config list FILE [--group PREFIX]`** — dump every setting. `data`:
`{ "file", "count", "settings": [ {path, name, label, type, settable, value,
...}, ... ] }`. `path` is dotted (e.g. `basic.beep`). `type` ∈ `boolean,
integer, float, list, map, string, compound`. Integers include `min`/`max`;
lists/maps include `options`. `--group basic.` filters by path prefix.

**`config get FILE --name NAME`** — one setting. `NAME` is a full path
(`basic.beep`) or a bare name if unambiguous (`beep`). Ambiguous bare name →
exit 2 (it lists the candidate paths); unknown → exit 6. `data`:
`{ "file", "setting": {...} }`.

**`config set FILE --name NAME --value VAL [--confirm]`** — change one setting.
- Values are coerced to the setting's type: booleans accept
  `true/false/yes/no/on/off/1/0`; list/map values must be one of the setting's
  `options`; integers/floats are range-checked by the driver.
- **Dry-run is the default**: validates + reports `{ "path", "old", "new",
  "dry_run": true }` without writing. `--confirm` writes the image and returns
  `{ ..., "written": true }`.
- Invalid value / out-of-range / bad option → exit 3. Unknown setting → exit 6.
- Compound (multi-value) settings and settings with a device-side action
  (e.g. the boot-screen image) can't be set here → exit 2; use the dedicated
  command.

Typical flow: `download -o r.img` → `config set r.img --name ... --confirm` →
`upload -i r.img --confirm`.
