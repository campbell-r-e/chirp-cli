# chirpcli — workflow recipes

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

```
# 1. Confirm the model exists.
chirpcli --json radios list --vendor Baofeng

# 2. Back up the radio (restore point).
chirpcli --json download --radio MODEL --port PORT -o backup.img

# 3. Area repeaters. You provide Seattle's coords + state (WA).
chirpcli --json query repeaterbook \
    --state Washington --lat 47.606 --lon -122.332 --dist 40 \
    --bands 2m,70cm -o repeaters.csv

# 4. Add weather + any presets, dedup.
chirpcli --json channels merge repeaters.csv \
    --stock "US NOAA Weather Alert" --dedup -o proposed.csv

# 5. Validate against the exact model. Exit 3 => fix/drop, re-run. Do NOT skip.
chirpcli --json channels validate proposed.csv --for MODEL

# 6. Dry-run and SHOW the diff to the user. (dry-run is default)
chirpcli --json program backup.img proposed.csv --radio MODEL --port PORT

# 7. Only after the user approves the diff:
chirpcli --json program backup.img proposed.csv --radio MODEL --port PORT --confirm

# 8. Optional verify.
chirpcli --json download --radio MODEL --port PORT -o after.img
chirpcli --json channels list after.img
```

At step 5, if `errors > 0`: read `error.details`, then either
`chirpcli --json channels erase proposed.csv --number N` for each offender, or
`channels set` to correct it, and re-validate until exit 0.

---

## Workflow B — Build & validate offline (no radio connected)

Prepare everything before hardware is available. Use any saved `.img` for the
dry-run, or skip the dry-run until the radio is connected.

```
chirpcli --json query repeaterbook --state Oregon --lat 45.52 --lon -122.68 \
    --dist 30 --bands 2m,70cm -o repeaters.csv
chirpcli --json channels list-stock
chirpcli --json channels merge repeaters.csv --stock "US NOAA Weather Alert" \
    --dedup -o proposed.csv
chirpcli --json channels validate proposed.csv --for MODEL
# Optional dry-run against an existing image:
chirpcli --json program some_saved.img proposed.csv
```

---

## Workflow C — Just back up a radio

```
chirpcli --json download --radio MODEL --port PORT -o backup-$(date +%F).img
```

`data.memory_bounds` confirms the radio answered. Keep the file safe.

---

## Workflow D — Restore a backup (advanced)

Only to put a known-good image back. This bypasses the per-channel gate.

```
chirpcli --json upload --radio MODEL --port PORT -i backup.img            # dry-run
chirpcli --json upload --radio MODEL --port PORT -i backup.img --confirm  # write
```

---

## Workflow E — GMRS radio

```
chirpcli --json query repeaterbook --service gmrs --state Washington \
    --lat 47.606 --lon -122.332 --dist 40 -o gmrs.csv
chirpcli --json channels merge gmrs.csv --stock "US FRS and GMRS Channels" \
    --dedup -o proposed.csv
chirpcli --json channels validate proposed.csv --for MODEL
```

---

## Workflow F — Set a boot screen image (BF5RM family)

> "Put this picture on my 5RM's startup screen."

```
# 1. Confirm the radio supports it.
chirpcli --json bootscreen info --radio MODEL
#    -> data.boot_screen must be true; note data.target_size (e.g. 160x128)

# 2. Dry-run: auto-scales + validates the image offline (no port write).
chirpcli --json bootscreen upload --radio MODEL --port PORT --image pic.png
#    -> data.dry_run true, data.target_size, data.bytes. Report to the user.

# 3. After the user approves, write it (channels untouched):
chirpcli --json bootscreen upload --radio MODEL --port PORT --image pic.png --confirm
```

Pass any `.bmp` / `.png` / `.jpg` at any size — the CLI scales it for you. If
`bootscreen info` returns `boot_screen: false`, the model can't do this; say so
rather than attempting it.

## Workflow G — Change a radio setting

> "Turn off the beep on my UV-5R" / "set the squelch to 3".

`config` edits settings on an image, so download -> edit -> upload:

```
chirpcli --json download --radio MODEL --port PORT -o r.img
chirpcli --json config list r.img --group basic.        # find the setting/path
chirpcli --json config get r.img --name beep            # inspect current value
chirpcli --json config set r.img --name beep --value false   # dry-run: old->new
chirpcli --json config set r.img --name beep --value false --confirm
chirpcli --json upload --radio MODEL --port PORT -i r.img --confirm   # push it back
```

`config list` shows each setting's `type`, `value`, and (for lists) the valid
`options`. Set a value that's out of range / not an option and it fails at
exit 3 before anything is written.

## Workflow H — Edit individual channels

> "Add a simplex channel" / "delete channel 7".

Works on a CSV directly, no radio needed until you program:

```
chirpcli --json channels list working.csv
chirpcli --json channels set working.csv --number 5 \
    --freq 146.520 --name Simplex --mode FM
chirpcli --json channels set working.csv --number 6 \
    --freq 147.000 --name Repeater --duplex - --offset 0.600 \
    --tmode Tone --rtone 100.0
chirpcli --json channels erase working.csv --number 7
```

Bad field values (e.g. an invalid tone) fail at exit 3. Then validate +
program as in Workflow A.

## Workflow I — Start from a stock preset

> "Load the NOAA weather channels" / "GMRS/FRS channels".

```
chirpcli --json channels list-stock                       # see available presets
chirpcli --json channels import-stock \
    --name "US NOAA Weather Alert" -o weather.csv
chirpcli --json channels validate weather.csv --for MODEL
```

Presets are plain CSVs, so you can `merge` them with area repeaters
(Workflow A step 4) or program them directly.

## Handling common outcomes

- **`query` returns `count: 0`** — the state DB had no matches for the filter.
  Not an error. Widen `--dist`, drop `--open-only`, or broaden `--bands`.
- **`query` reports `skipped > 0`** — those are D-STAR/DV repeaters that can't
  live in generic CSV. Fine to ignore unless the user specifically wants D-STAR
  (which needs a D-STAR-capable radio and CHIRP's native path).
- **`validate` exit 3** — never work around it. An out-of-band channel on a
  transmitter is an FCC/legal problem. Fix the data or pick a compatible model.
- **`program` exit 4** — serial/write error. Check the port name, cable,
  driver, and that the radio is on and in the right mode. Re-run the backup
  first if a partial write is suspected, then compare with `channels list`.
- **exit 6 on a model** — the id is wrong. Re-list with
  `radios list --vendor <prefix>` and use the exact string.
