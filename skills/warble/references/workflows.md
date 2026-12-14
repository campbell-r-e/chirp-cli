# warble — workflow recipes

Concrete command sequences. Substitute the model, port, place, and file names.
Every command uses `--json`; check the exit code after each. Stop on any
non-zero exit and report `error.message` / `error.details` to the user.

## Placeholders

- `MODEL` — exact model id, e.g. `Baofeng_UV-5R` (verify with `radios list`).
- `PORT` — serial port, e.g. `/dev/tty.usbserial-10` (mac), `COM5` (win),
  `/dev/ttyUSB0` (linux).
- `LAT/LON/STATE` — you supply these from the place name; the CLI validates
  ranges (lat ±90, lon ±180, dist 0–7000 km) but does not geocode.

---

## Workflow A — Program a radio for a place (full, with hardware)

> "Program my UV-5R for the Seattle area."

Name the run once, up front, and reuse the variables. Every file this workflow
writes is stamped with it, so running the workflow twice in one directory cannot
overwrite anything from the first run.

```
# 0. Stamp this run. Do this FIRST — everything below depends on it.
STAMP=$(date +%F-%H%M)
BACKUP="backup-MODEL-$STAMP.img"

# 1. Confirm the model exists.
warble --json radios list --vendor Baofeng

# 2. Back up the radio (restore point).
#    NEVER a fixed name like backup.img: run this workflow, program the radio,
#    run it again, and a fixed name overwrites the restore point with the
#    already-programmed state. download does not warn before overwriting.
warble --json download --radio MODEL --port PORT -o "$BACKUP"

# 3. Area repeaters. You provide Seattle's coords + state (WA).
warble --json query repeaterbook \
    --state Washington --lat 47.606 --lon -122.332 --dist 40 \
    --bands 2m,70cm -o "repeaters-$STAMP.csv"

# 4. Add weather + any presets, dedup.
warble --json channels merge "repeaters-$STAMP.csv" \
    --stock "US NOAA Weather Alert" --dedup -o "proposed-$STAMP.csv"

# 5. Validate against the exact model. Exit 3 => fix/drop, re-run. Do NOT skip.
warble --json channels validate "proposed-$STAMP.csv" --for MODEL

# 6. Dry-run and SHOW the diff to the user. (dry-run is default)
warble --json program "$BACKUP" "proposed-$STAMP.csv" --radio MODEL --port PORT

# 7. Only after the user approves the diff:
warble --json program "$BACKUP" "proposed-$STAMP.csv" \
    --radio MODEL --port PORT --confirm

# 8. Optional verify. Also dated — this is a second image, not a replacement.
warble --json download --radio MODEL --port PORT -o "after-$STAMP.img"
warble --json channels list "after-$STAMP.img"
```

At step 5, if `errors > 0`: read `error.details`, then either
`warble --json channels erase "proposed-$STAMP.csv" --number N` for each
offender, or `channels set` to correct it, and re-validate until exit 0.

**If you are running these as separate steps across several turns**, `$STAMP` will
not survive between shells — read the actual filename back from the earlier
command's JSON (`data.output`) rather than retyping it or falling back to a bare
`backup.img`.

---

## Workflow B — Build & validate offline (no radio connected)

Prepare everything before hardware is available. Use any saved `.img` for the
dry-run, or skip the dry-run until the radio is connected.

```
warble --json query repeaterbook --state Oregon --lat 45.52 --lon -122.68 \
    --dist 30 --bands 2m,70cm -o repeaters.csv
warble --json channels list-stock
warble --json channels merge repeaters.csv --stock "US NOAA Weather Alert" \
    --dedup -o proposed.csv
warble --json channels validate proposed.csv --for MODEL
# Optional dry-run against an existing image:
warble --json program some_saved.img proposed.csv
```

---

## Workflow C — Just back up a radio

```
warble --json download --radio MODEL --port PORT -o backup-$(date +%F).img
```

`data.memory_bounds` confirms the radio answered. Keep the file safe.

---

## Workflow D — Restore a backup (advanced)

Only to put a known-good image back. This bypasses the per-channel gate.

```
warble --json upload --radio MODEL --port PORT -i backup.img            # dry-run
warble --json upload --radio MODEL --port PORT -i backup.img --confirm  # write
```

---

## Workflow E — GMRS radio

```
warble --json query repeaterbook --service gmrs --state Washington \
    --lat 47.606 --lon -122.332 --dist 40 -o gmrs.csv
warble --json channels merge gmrs.csv --stock "US FRS and GMRS Channels" \
    --dedup -o proposed.csv
warble --json channels validate proposed.csv --for MODEL
```

---

## Workflow F — Set a boot screen image (BF5RM family)

> "Put this picture on my 5RM's startup screen."

```
# 1. Confirm the radio supports it.
warble --json bootscreen info --radio MODEL
#    -> data.boot_screen must be true; note data.target_size (e.g. 160x128)

# 2. Dry-run: auto-scales + validates the image offline (no port write).
warble --json bootscreen upload --radio MODEL --port PORT --image pic.png
#    -> data.dry_run true, data.target_size, data.bytes. Report to the user.

# 3. After the user approves, write it (channels untouched):
warble --json bootscreen upload --radio MODEL --port PORT --image pic.png --confirm
```

Pass any `.bmp` / `.png` / `.jpg` at any size — the CLI scales it for you. If
`bootscreen info` returns `boot_screen: false`, the model can't do this; say so
rather than attempting it.

## Workflow G — Change a radio setting

> "Turn off the beep on my UV-5R" / "set the squelch to 3".

`config` edits settings on an image, so download -> edit -> upload:

```
# Dated name here too — this image is about to be EDITED and pushed back, so a
# fixed r.img from a previous session is the worst thing to overwrite or reuse.
IMG="settings-MODEL-$(date +%F-%H%M).img"

warble --json download --radio MODEL --port PORT -o "$IMG"
warble --json config list "$IMG" --group basic.       # find the setting/path
warble --json config get "$IMG" --name beep           # inspect current value
warble --json config set "$IMG" --name beep --value false   # dry-run: old->new
warble --json config set "$IMG" --name beep --value false --confirm
warble --json upload --radio MODEL --port PORT -i "$IMG" --confirm  # push it back
```

Never `upload` an `.img` you did not download in this same session. A stale image
pushed back to the radio silently reverts every channel and setting changed since
it was taken.

`config list` shows each setting's `type`, `value`, and (for lists) the valid
`options`. Set a value that's out of range / not an option and it fails at
exit 3 before anything is written.

## Workflow H — Edit individual channels

> "Add a simplex channel" / "delete channel 7".

Works on a CSV directly, no radio needed until you program:

```
warble --json channels list working.csv
warble --json channels set working.csv --number 5 \
    --freq 146.520 --name Simplex --mode FM
warble --json channels set working.csv --number 6 \
    --freq 147.000 --name Repeater --duplex - --offset 0.600 \
    --tmode Tone --rtone 100.0
warble --json channels erase working.csv --number 7
```

Bad field values (e.g. an invalid tone) fail at exit 3. Then validate +
program as in Workflow A.

## Workflow I — Start from a stock preset

> "Load the NOAA weather channels" / "GMRS/FRS channels".

```
warble --json channels list-stock                       # see available presets
warble --json channels import-stock \
    --name "US NOAA Weather Alert" -o weather.csv
warble --json channels validate weather.csv --for MODEL
```

Presets are plain CSVs, so you can `merge` them with area repeaters
(Workflow A step 4) or program them directly.

## Handling common outcomes

- **`query` returns `count: 0`** — the state DB had no matches for the filter.
  Not an error. Widen `--dist`, drop `--open-only`, or broaden `--bands`.
- **`query` reports `skipped > 0`** — those are D-STAR/DV repeaters that can't
  live in generic CSV. Fine to ignore unless the user specifically wants D-STAR
  (which needs a D-STAR-capable radio and the native driver path).
- **`validate` exit 3** — never work around it. An out-of-band channel on a
  transmitter is an FCC/legal problem. Fix the data or pick a compatible model.
- **`program` exit 4** — serial/write error. Check the port name, cable,
  driver, and that the radio is on and in the right mode. Re-run the backup
  first if a partial write is suspected, then compare with `channels list`.
- **exit 6 on a model** — the id is wrong. Re-list with
  `radios list --vendor <prefix>` and use the exact string.
