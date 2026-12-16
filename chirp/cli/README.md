# warble

`warble` is a JSON-first command-line interface for radio programming. It backs up radios,
queries repeater sources, builds and validates channel lists, and writes them to
hardware behind an explicit confirmation gate.

Every command prints a single JSON object with `--json` and exits on a stable
set of codes, so it scripts cleanly. Without `--json` it prints human-readable
text instead.

## Install and run

```console
$ uv tool install git+https://github.com/campbell-r-e/warble
$ warble --help
```

## Global flags

| Flag | Meaning |
| --- | --- |
| `--json` | Emit one JSON envelope on stdout instead of human text |
| `--version` | Print the warble version |
| `--help` | Usage for any command or subcommand |

The standard logging flags (`-q`, `-v`, `--log FILE`, `--log-level LEVEL`) are also
accepted.

## Output contract

Success:

```json
{"status": "ok", "command": "program", "data": {"written": 35}}
```

Failure:

```json
{"status": "error", "command": "program",
 "error": {"code": "validation", "message": "2 channel(s) rejected by Baofeng_5RM",
           "details": [{"number": 7, "reason": "Frequency out of range"}]}}
```

If a command succeeds but its result cannot be rendered, the envelope is
`{"status": "ok", "command": ..., "data": {}, "render_error": "..."}` with
exit 0: the work was done, only the result data was lost.

`command` is the dotted subcommand path (`channels.validate`,
`query.repeaterbook`, …).

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Generic / internal error |
| 2 | Usage error (bad arguments) |
| 3 | Validation — a channel failed the safety gate, or `config set` rejected a value |
| 4 | Hardware — serial or radio I/O failure, or saving an image/backup file failed |
| 5 | Network — a query source failed |
| 6 | Not found — unknown model, missing file, unknown stock config |

## Commands

### `radios` — discover models

```console
$ warble radios list --vendor Baofeng
$ warble radios detect --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2
```

`detect` resolves the exact variant within a driver family by probing the
connected radio.

### `download` — back up a radio

```console
$ warble download --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 -o uv5rm.img
```

Reads the radio into an `.img` file. Always do this before programming.

### `query` — pull repeaters from online sources

```console
$ warble query repeaterbook --state Indiana --lat 40.19 --lon -85.39 \
    --dist 40 --bands 2m,70cm --open-only -o muncie.csv
```

Options: `--country`, `--state` (required), `--lat`/`--lon`/`--dist` for
proximity, `--bands`, `--modes`, `--service {amateur,gmrs}`, `--filter`,
`--open-only`, `--fm-convert`.

```console
$ warble query indianahamradio --county Delaware --bands 2m,70cm -o delaware.csv
```

Indiana repeaters from indianahamradio.com, in the same CSV format and JSON
envelope. Options: `--county` (one county; default statewide), `--bands`
(alias `--band`), `--modes` (`FM,DMR,DN,DV`), `--confirmed-only` (only machines
a club's own page confirms; drops coordinator-only and unconfirmed listings),
`-o` (required). Results are cached in `~/.chirp/indianahamradio/` for a day
and revalidated by ETag. A row with no mode is taken as FM. A row with no
offset gets the band-plan offset, marked "offset inferred" in its comment and
counted in `offset_inferred`; simplex and calling frequencies stay simplex and
are counted in `offset_unknown`. If the site cannot be read and an old cache
is used, `data.stale` is `true` with `stale_reason` and `cache_age_hours`
(and a warning line in non-JSON mode). `data` also carries `credit`,
`sources` and `skipped_rows` (no usable frequency, reported off the air, or a
mode with no channel equivalent).

### `channels` — build and check channel lists offline

```console
$ warble channels list uv5rm.img
$ warble channels list-stock
$ warble channels import-stock --name "NOAA Weather Alert" -o noaa.csv
$ warble channels merge muncie.csv --add noaa.csv --stock "GMRS Channels" \
    --dedup -o final.csv
$ warble channels set final.csv --number 1 --name "W9NLR" --freq 146.760 \
    --duplex - --offset 0.600 --tmode Tone --rtone 131.8
$ warble channels erase final.csv --number 12
$ warble channels validate final.csv --for Baofeng_5RM
```

`validate` is the offline safety preview: it checks every channel against the
target model's real limits and exits 3 with per-channel reasons if any would be
rejected. `set` accepts `--name`, `--freq`, `--mode`, `--duplex`, `--offset`,
`--tmode`, `--rtone`, `--ctone`, `--dtcs`, `--dtcs-polarity`, `--tuning-step`,
and `--comment`.

### `program` — the safe write path

```console
# preview (default)
$ warble program uv5rm.img final.csv --radio Baofeng_5RM

# write, after backing the radio up first
$ warble --json program uv5rm.img final.csv \
    --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 --confirm
```

`current` is a fresh image of the radio, `proposed` is the channel CSV. Every
channel goes through the safety gate first — if any is rejected, nothing is
written. Without `--confirm` the command is a dry run and reports the diff
(`added` / `changed` / `unchanged`). With `--confirm` it saves a backup before
the first write unless `--no-backup` is given; `--backup PATH` sets the
filename. Writing to hardware (`--port`) with `--no-backup` is refused (exit
2) unless you also pass `--i-understand-no-restore`, because no restore point
would exist; an offline image write with `--no-backup` needs no extra flag. The
default name carries the current UTC time (`--when` overrides it
for reproducible runs), and an existing backup file is never overwritten.

The write uses the supplied image as its base rather than re-reading the radio,
because clone-mode Baofengs cannot download and upload in the same serial
session — so download a fresh backup right before programming. For the same
reason the backup `program` saves is a copy of that input image, **not a fresh
read of the radio** (`backup_source` is `input_image` in the result); the
`download` you ran first is the real restore point. `download -o` and
`program` both refuse to overwrite an existing file.

After a hardware write, `program` reads the radio back in a new serial session
and compares every written channel (frequency, duplex, offset, tones, mode,
name, skip, power, empty) with what was sent. The result carries
`verify: {status, checked, mismatches}`:

- `ok`: the written channel fields matched on read-back. Special or extra
  memories, settings and bank data are not verified.
- `mismatch`: exit 4 (`hardware`). The write completed but the radio differs;
  `error.details` has the backup path and each `{slot, field, wrote, read}`.
- `unreadable`: exit 0 with a `warning`. The write is done, but the read-back
  session failed (some radios, such as the UV17Pro/5RM family, need a power
  cycle between sessions). Power-cycle the radio and run `download` to
  confirm. This is deliberately not an error, because the write succeeded.
- `skipped`: `--no-verify` was given, or the write was to an image file.

`upload` verifies the same way across every memory slot and also takes
`--no-verify`. `bootscreen upload` reports `verify.status` `skipped` because
the radio cannot read back a boot screen. The MCP write tools always verify.

### `config` — read and edit settings on an image

```console
$ warble config list uv5rm.img --group Basic
$ warble config get uv5rm.img --name "Beep"
$ warble config set uv5rm.img --name "Beep" --value False --confirm
```

Edits the `.img` file only. Upload it with `program` or `upload` to apply.

### `bootscreen` — boot-screen images (BF5RM family)

```console
$ warble bootscreen info --radio Baofeng_5RM
$ warble bootscreen upload --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 \
    --image logo.png --confirm
```

Accepts bmp/png/jpg and auto-scales to the radio's screen.

### `upload` — advanced raw write

```console
$ warble upload --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 \
    -i uv5rm.img --confirm
```

Pushes an image straight to the radio. This bypasses the validation gate and
the automatic backup that `program` gives you — prefer `program`.

## Safety

Nothing touches a radio without `--confirm`. A run without it is always a
preview. Back up with `download` before any write, and keep the backup.

## Where the code lives

- `chirp/cli/app.py` — argparse dispatch and the error/exit-code boundary
- `chirp/cli/output.py` — the JSON envelope, exit codes, `CliError`
- `chirp/cli/banner.py` — the ASCII bird shown by `warble banner` and, on a
  terminal, by `warble --version`
- `chirp/cli/radio_io.py` — serial and image I/O helpers
- `chirp/cli/commands/` — one module per command
- `chirp/services/` — UI-agnostic logic behind the commands
