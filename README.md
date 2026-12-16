<p align="center"><img src="docs/logo/logo.svg" width="160" alt="Warble logo: a round amber bird with an antenna, singing radio waves"></p>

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
$ uv tool install git+https://github.com/campbell-r-e/warble
$ warble --version
```

`pipx install git+https://github.com/campbell-r-e/warble` works too.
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

Indiana: `warble query indianahamradio --county Delaware -o delaware.csv`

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
Warble then reads the radio back and compares the channel fields it wrote
(`verify` in the result; `--no-verify` skips it). Special or extra memories,
settings and bank data are not verified.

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

## Use with the Claude desktop app

**Not yet live-tested with a real radio.** The server is tested with images,
mocks and fake serial ports only. Try it on a spare radio, with a backup, and
read each approval prompt before you accept it.

`warble-mcp` is a local server (stdio) that gives the Claude desktop app a
fixed set of typed tools. It has no shell, no file editing and no "run warble
with arguments" tool, so chat can do only what the tools allow.

Install it with the `mcp` extra:

```console
$ uv tool install 'warble[mcp] @ git+https://github.com/campbell-r-e/warble'
$ which warble-mcp        # Windows: where warble-mcp
```

Then add it to `claude_desktop_config.json` (macOS:
`~/Library/Application Support/Claude/claude_desktop_config.json`; Windows:
`%APPDATA%\Claude\claude_desktop_config.json`) and restart the app. Use the
full path printed above if the app cannot find the command:

```json
{
  "mcpServers": {
    "warble": {
      "command": "warble-mcp"
    }
  }
}
```

How approvals work:

- **Read tools** (`radios_list`, `radios_detect`, `download`,
  `query_repeaterbook`, `query_indianahamradio`, `channels_*`, `config_list`, `config_get`,
  `bootscreen_info`, and the previews `program_dry_run`,
  `upload_image_preview`, `bootscreen_preview`) are safe to set to "Always
  allow". Some create a new local file (backups, merged lists); they refuse to
  overwrite an existing file.
- **Write tools** (`program_write`, `upload_image`, `bootscreen_upload`,
  `config_set`) are marked destructive. Approve each one every time.
- A radio write needs a fresh preview. `program_dry_run` returns a `plan_id`
  tied to the exact image and CSV contents, radio and port. `program_write`
  takes only that `plan_id`, and refuses one that is unknown, older than 10
  minutes, already used, or whose files changed since the preview.
- Backups are always on and never overwrite a file. As with the CLI, the
  backup made by `program_write` is a copy of the image you supplied, not a
  fresh read of the radio, so download a fresh image right before writing.
  `backup_dir` (optional) must be an existing, writable folder.
- A raw restore (`upload_image_preview`) or boot-screen upload
  (`bootscreen_preview`) needs a `backup_image`: run the `download` tool first
  (it uses its own port session) and pass the file it saved. Only files
  saved by `download` since the server started count, so a copy of an older
  image is refused. The file must be unchanged since the download, under 30
  minutes old, the same radio model, and different in content from the image
  being uploaded. It is hashed into the plan, so changing it afterward voids
  the plan.
- Write results include a one-line `summary` (radio, port, image, channel
  count).
- If `warble-mcp` was installed without the `[mcp]` extra it prints how to
  install it and exits 1.

## License

Warble is licensed GPL-3.0-only. It is derived from CHIRP
(https://chirpmyradio.com), copyright Dan Smith (KK7DS) and contributors. See
[`NOTICE`](NOTICE) and [`COPYING`](COPYING).
