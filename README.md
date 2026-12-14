# Warble

**A friendlier way to program your radio.**

Warble is a JSON-first command-line tool for safely loading channels,
settings, and boot screens onto amateur & GMRS radios.
It sequences the safe path for you — back up first, query nearby repeaters,
merge stock lists, validate every channel against your exact model, preview the
diff, then write — and every command speaks a stable JSON envelope with
predictable exit codes, so it drives cleanly from scripts and agents.

```console
$ warble --json program uv5rm.img muncie.csv \
    --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 --confirm
{"status":"ok","command":"program","data":{"written":35,"backup":"warble-backup-Baofeng_5RM-2026-12-14T153000Z.img", ...}}
```

Warble is headless: it installs as a single command-line tool on macOS, Linux
and Windows, with no wxPython and no desktop app.

## Quick start

### 1. Install

You need Python 3.12 or newer and git. The easiest installer is
[uv](https://docs.astral.sh/uv/):

```console
$ uv tool install git+https://github.com/campbell-r-e/chirp-cli
$ warble --version
```

`pipx install git+https://github.com/campbell-r-e/chirp-cli` works too.
Install from GitHub as shown: the `warble` package on PyPI is an unrelated
project.

To update later: `uv tool upgrade warble` (or `pipx upgrade warble`).

### 2. Find your radio and its port

Plug in the programming cable, then find the model name warble uses:

```console
$ warble radios list --vendor Baofeng
```

The serial port is usually:

- **macOS:** `/dev/cu.usbserial-…` (`ls /dev/cu.*`)
- **Linux:** `/dev/ttyUSB0`. Add yourself to the `dialout` group (or
  `uucp` on Arch) if you get "permission denied".
- **Windows:** `COM3`, `COM4`, … (see Device Manager)

### 3. Back up the radio first

```console
$ warble download --radio Baofeng_5RM --port /dev/ttyUSB0 -o my-radio.img
```

Keep this file. It is the radio's full memory and your restore point.

### 4. Build a channel list

Start from what is on the radio, then add nearby repeaters and stock lists:

```console
$ warble query repeaterbook --state Indiana --lat 40.19 --lon -85.39 \
    --dist 40 --bands 2m,70cm -o repeaters.csv
$ warble channels import-stock --name "US NOAA Weather Alert" -o noaa.csv
$ warble channels merge my-radio.img --add repeaters.csv --add noaa.csv \
    --dedup -o new.csv
```

`--dist` is in kilometers. `warble channels list-stock` shows every stock list
(FRS/GMRS, MURS, marine, calling frequencies, …). You can also edit `new.csv`
in a spreadsheet, or with `warble channels set` and `warble channels erase`.

### 5. Check it against your radio

```console
$ warble channels validate new.csv --for Baofeng_5RM
$ warble program my-radio.img new.csv --radio Baofeng_5RM --port /dev/ttyUSB0
```

`validate` rejects any channel your exact model can't store (out-of-band
frequency, unsupported tone or mode). `program` without `--confirm` is a dry
run: it shows what would be added and changed and writes nothing.

### 6. Write it

```console
$ warble program my-radio.img new.csv --radio Baofeng_5RM --port /dev/ttyUSB0 --confirm
```

Before writing, warble saves a timestamped backup
(`warble-backup-<model>-<time>.img`). The backup is a copy of `my-radio.img`,
so download a fresh image first if you changed the radio by hand since.

### Restore a backup

```console
$ warble upload --radio Baofeng_5RM --port /dev/ttyUSB0 -i my-radio.img --confirm
```

### More

- `warble config list my-radio.img` / `config set` edit radio settings (beep,
  squelch, …) on an image, which you then upload.
- `warble bootscreen upload` puts a picture on the startup screen (BF5RM
  family).
- Add `--json` right after `warble` for machine-readable output; see
  [`chirp/cli/README.md`](chirp/cli/README.md) for the output contract and exit
  codes.
- Nothing is written to a radio without `--confirm`.

## License

Warble is licensed GPL-3.0-only. It is derived from CHIRP
(https://chirpmyradio.com), copyright Dan Smith (KK7DS) and contributors. See
[`NOTICE`](NOTICE) and [`COPYING`](COPYING).
