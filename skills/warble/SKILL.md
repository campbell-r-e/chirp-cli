---
name: warble
description: Safely program an amateur/GMRS radio for a location using warble. Use when the user wants to program, load, or set up channels/repeaters on a radio (e.g. "program my UV-5R for the Seattle area", "add GMRS channels to my Baofeng", "back up my radio", "load NOAA weather channels"), edit a radio setting (e.g. "turn off the beep", "set the squelch"), or set a radio's boot/startup screen image (e.g. "put this picture on my 5RM's boot screen"). Orchestrates warble's JSON commands: back up, query area repeaters, build+validate a channel list, then dry-run and write; edit the settings tree on an image; and upload an auto-scaled boot-screen image on supported radios. Never writes to hardware without an explicit confirmed step.
---

# warble — program a radio for an area, safely

`warble` is a JSON-first CLI over a radio-driver engine. This skill sequences
its commands to fulfil requests like *"program my UV-5R for the Seattle area."*

**You carry no radio logic.** Every safety property — no out-of-band channel,
no write without confirmation, auto-backup, per-channel validation — is
enforced by `warble` itself. Your job is to sequence commands, read their
JSON, branch on exit codes, and get explicit human sign-off before any write.

## Golden rules (do not violate)

1. **Always pass `--json`** and parse the one-line envelope on stdout. Branch
   on the process **exit code**, not on prose.
2. **Never run `program --confirm` (or `upload --confirm`) until** you have (a)
   run `channels validate --for <MODEL>` clean, (b) run `program` in dry-run
   and shown the user the diff, and (c) received explicit approval to write.
3. **Never skip the backup, and never reuse a backup filename.** Do not pass
   `--no-backup` unless the user explicitly insists; a hardware write with
   `--no-backup` is refused (exit 2) unless `--i-understand-no-restore` is also
   passed, which you must never add on your own. Every `download` target gets
   a dated, model-qualified name. `download` and `program` refuse (exit 2) to
   overwrite an existing file, so a second run cannot silently replace the
   restore point from the first.
4. **You supply geography, the CLI validates it.** Turn a place name into
   `--lat/--lon/--state`; the CLI has no geocoder. If unsure of the state or
   coordinates, ask the user.
5. **Confirm the exact model** before writing. If the user names a family, use
   `radios detect` or ask; a wrong model is a wrong (possibly out-of-band)
   write.

## Invoking warble

Run via the `warble` console script if installed, otherwise
`python -m chirp.cli.app`. It needs a Python 3.12
environment with the dependencies (`pyserial`, `requests`, `lark`, `Pillow`, …)
installed. Every command accepts `--json` immediately after the program name:

```
warble --json <command> [args]
```

**Greeting.** At the start of a radio session, run `warble banner` once
(no `--json`) and show its output to the user exactly as printed, in a code
block. Don't redraw or change the bird; warble's copy is the only one.

Read `references/cli-reference.md` for the full command/flag surface and the
exact envelope + exit-code contract. Read `references/workflows.md` for
step-by-step recipes. Load them as needed — don't guess flags.

## MCP tools (desktop app)

If warble is also installed as an MCP server (`warble-mcp`, extra `[mcp]`),
its typed tools mirror the commands below. A radio write is two steps: a
preview call (`program_dry_run`, `upload_image_preview`, `bootscreen_preview`)
returns a `plan_id`, and the write tool (`program_write`, `upload_image`,
`bootscreen_upload`) takes only that `plan_id`. Plans are single use, expire
in about 10 minutes and are refused if an input file changed. Backups are
always on; a raw restore or boot-screen upload also needs `backup_image`, a
fresh file saved by the MCP `download` tool for the same radio (last 30
minutes). It is not yet live-tested with a real radio.

## The main workflow: "program my radio for <place>"

Do these in order. Stop and report if any step returns a non-zero exit code.

1. **Identify the radio and port.** Ask for the model (e.g. `Baofeng_UV-5R`)
   and serial port (e.g. `/dev/tty.usbserial-*`, `COM5`). Confirm the model
   string against `warble --json radios list --vendor <prefix>`. Optionally
   `radios detect --radio <family> --port <port>` to pin the exact variant.

2. **Back up first, to a dated filename.**
   `download --radio <MODEL> --port <PORT> -o backup-<MODEL>-$(date +%F-%H%M).img`.
   Keep this file — it is the restore point. (`data.memory_bounds` confirms the
   radio answered.)

   **Never write a backup to a fixed name like `backup.img`.** Run the workflow
   once, program the radio, run it again, and a fixed name overwrites the restore
   point with the *already-modified* radio state — the only copy of the original
   is gone, silently, at the exact moment you would need it. `download` does not
   warn before overwriting. Same rule for `r.img` in the settings workflow.

3. **Query area repeaters.** Translate the place into coordinates + state, then
   `query repeaterbook --state <ST> --lat <LAT> --lon <LON> --dist <KM>
   --bands 2m,70cm -o repeaters.csv`. Note `data.count` and any
   `data.skipped` (D-STAR/DV rows that can't be stored in plain CSV).
   For Indiana, `query indianahamradio [--county NAME] [--bands 2m,70cm]
   [--confirmed-only] -o repeaters.csv` is a second source with the same
   output; check `data.skipped_rows`, `data.offset_inferred` (band-plan offset,
   marked "offset inferred") and `data.offset_unknown` (saved simplex), and
   warn the user if `data.stale` is true (old cache used; see
   `stale_reason`, `cache_age_hours`). A row with no mode is FM. Prefer
   `--confirmed-only` when unsure.

4. **Add presets (optional).** Merge stock lists (e.g. NOAA weather, GMRS/FRS)
   with `channels merge repeaters.csv --stock "US NOAA Weather Alert" --dedup
   -o proposed.csv`. List available presets with `channels list-stock`.

5. **Validate against the exact model** — the offline safety preview:
   `channels validate proposed.csv --for <MODEL>`.
   - Exit `0`: every channel fits. Continue.
   - Exit `3`: **stop.** `error.details` lists each rejected channel and why
     (out-of-band, unsupported mode/tone, …). Fix or drop those channels
     (`channels erase`/`set`) and re-validate. Do **not** proceed to write.

6. **Dry-run the write and show the diff.**
   `program <BACKUP.img> proposed.csv --radio <MODEL> --port <PORT>` (dry-run is
   the default). Present `data.diff` (added/changed/unchanged) to the user in
   plain language and ask for explicit approval.

7. **Write, only after approval.** Re-run the same command with `--confirm`.
   The CLI saves a backup before writing and reports `data.written` +
   `data.backup`. **That backup is a copy of the input image you passed as
   `current` (`data.backup_source` is `"input_image"`), not a fresh read of the
   radio** — the radio is not read during `program --port`. The real restore
   point is the `download` from step 2, so make sure it was taken right before
   this write. Report both files to the user.

8. **Report the read-back.** A hardware `program` or `upload` reads the radio
   back and returns `data.verify.status`. Tell the user the status every time:
   - `ok`: the written channel fields matched on read-back (`checked` slots).
     Special or extra memories, settings and bank data are not verified, so
     do not say the whole radio was confirmed.
   - exit `4` with "verification found differences": the write is **not**
     good. Never call a mismatch a success; show `error.details` (slot, field,
     wrote, read) and the backup path, and offer to restore.
   - `unreadable` (exit `0`, plus `data.warning`): the write finished but is
     unconfirmed. Ask the user to power-cycle the radio, then `download` and
     `channels list` to confirm; do not say it is verified.
   - `skipped`: say it was not verified (`--no-verify`, an image file, or a
     boot screen the radio cannot read back).
   The MCP `program_write` and `upload_image` always verify; report their
   `verify` object the same way. Do not pass `--no-verify` unless the user asks.

## Reading results

Success: `{"status":"ok","command":"...","data":{...}}`, exit `0`.
Failure: `{"status":"error","command":"...","error":{"code":"...",
"message":"...","details":[...]}}`, exit `2/3/4/5/6`.

| Exit | Meaning | What to do |
|------|---------|-----------|
| 0 | ok | continue |
| 2 | usage/bad args | fix the command; don't retry blindly |
| 3 | validation — a channel failed the safety gate, or `config set` rejected a value | inspect `details`, fix the channel or value, never force |
| 4 | hardware / I/O — serial or radio I/O, or saving an image/backup file failed (disk full, permissions) | read `message`: check port, cable, radio power, or disk space; ask the user |
| 5 | network / query | retry or narrow the query; the DB may be empty for that state |
| 6 | not found — unknown model, missing file, unknown stock | correct the name/path |

## Radio settings (config)

To change a radio setting (beep, squelch, timeout, display options, …), edit
it on an **image**, then push the image back:

1. `download --radio <MODEL> --port <PORT> -o r.img`
2. `config list r.img [--group basic.]` to find the setting's dotted `path`,
   its `type`, and (for lists) the valid `options`.
3. `config set r.img --name <path> --value <val>` — **dry-run** shows
   `old → new` and validates without writing. An out-of-range/invalid value
   fails at exit 3.
4. Re-run with `--confirm` to write the image, then
   `upload --radio <MODEL> --port <PORT> -i r.img --confirm`.

`config` never talks to a live radio itself — it only edits the image file, so
it's safe to explore offline. See `references/workflows.md` Workflow G.

## Boot screen image

Some radios (the Baofeng **5RM / K5-Plus / UV-5RM Plus / AR-5RM** family) can
show a custom startup image. When the user gives you a picture to put on the
radio's boot screen:

1. **Check support:** `bootscreen info --radio <MODEL>`. If `data.boot_screen`
   is false, tell the user that model doesn't support it — don't try.
2. **Dry-run first (no `--port` write):**
   `bootscreen upload --radio <MODEL> --port <PORT> --image pic.png`. Dry-run
   is the default: it **auto-scales** the image to the display size
   (`data.target_size`, e.g. 160×128) and validates it *offline* without
   touching the radio. Report the target size and that the image is valid.
3. **Write, after the user confirms:** re-run with `--confirm`.

The CLI auto-scales any `.bmp` / `.png` / `.jpg` — you do **not** need to
resize the image yourself; just pass the file. It only writes the boot logo,
not channels. Unsupported model or missing file → exit 6.

## Offline / no-hardware mode

Everything except `download`/`upload`/`bootscreen --confirm` and the hardware
side of `program` works without a radio. You can build and validate a
`proposed.csv` entirely offline, run `program <image.img> proposed.csv` (no
`--port`) as a pure dry-run against a saved image, edit settings on an image
with `config` (it never touches hardware), and dry-run `bootscreen upload` to
confirm an image scales cleanly — all before the user connects hardware.
