# Copyright 2026 Campbell Reed
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

"""``chirpcli program`` -- the safe channel write path.

The heart of the safety model:

- Nothing is written without ``--confirm`` (dry-run is the default).
- Every proposed channel routes through ``import_logic.import_mem``; if any
  channel is incompatible with the destination, the whole run aborts and
  nothing is written.
- A backup of the destination's current state is taken before the first write
  (unless ``--no-backup``).
"""

from chirp import chirp_common, import_logic
from chirp.cli import radio_io
from chirp.cli.output import (
    CliError, EXIT_USAGE, EXIT_VALIDATION, EXIT_HARDWARE)


def register(sub):
    p = sub.add_parser("program", help="Safely program channels to a radio")
    p.add_argument("current",
                   help="Current radio image (.img) for offline dry-run/write")
    p.add_argument("proposed", help="Proposed channel list (CSV)")
    p.add_argument("--radio", help="Radio model (required with --port)")
    p.add_argument("--port", help="Serial port (hardware write)")
    p.add_argument("--dry-run", action="store_true",
                   help="Preview only; never write (default behavior)")
    p.add_argument("--confirm", action="store_true",
                   help="Required to actually write")
    p.add_argument("--no-backup", action="store_true",
                   help="Skip the pre-write backup")
    p.add_argument("--backup", help="Explicit backup file path")
    p.add_argument("--when", default="now",
                   help="ISO8601 timestamp for the backup filename")
    p.set_defaults(func=cmd_program, command_path="program")


def _open_destination(args):
    """Return (dst_radio, is_hardware, label).

    For a hardware write we base the destination on the provided ``current``
    image rather than reading the live radio first. Clone-mode Baofengs (the
    baofeng_uv17Pro family: UV-5RM, etc.) cannot do a download immediately
    followed by an upload in one serial session -- the upload's re-ident
    returns "Unexpected response from radio". So we mirror the GUI: edit an
    image, then open the port only for ``sync_out`` (done later in
    :func:`cmd_program`). The skill workflow downloads a fresh backup right
    before ``program``, so that image is the current radio state.
    """
    if args.port:
        if not args.radio:
            raise CliError("--radio is required with --port",
                           code="usage", exit_code=EXIT_USAGE)
        rclass = radio_io.resolve_radio_class(args.radio)
        dst = radio_io.radio_from_image(args.current)
        # Guard: the base image must be for the model we're about to write, or
        # we'd push a wrong (possibly out-of-band) layout to the radio.
        if not isinstance(dst, rclass):
            raise CliError(
                "current image is %s, not the requested --radio %s" % (
                    dst.__class__.__name__, args.radio),
                code="usage", exit_code=EXIT_USAGE)
        return dst, True, args.radio
    dst = radio_io.radio_from_image(args.current)
    label = args.radio or getattr(dst, "MODEL", None) or "image"
    return dst, False, label


def _diff(dst, plan):
    """Classify each planned memory vs its current value on the destination."""
    added, changed, unchanged = [], [], []
    for dmem in plan:
        try:
            cur = dst.get_memory(dmem.number)
        except Exception:
            cur = None
        if cur is None or cur.empty:
            added.append(dmem.number)
        elif cur.to_csv() != dmem.to_csv():
            changed.append(dmem.number)
        else:
            unchanged.append(dmem.number)
    return {"added": added, "changed": changed, "unchanged": unchanged,
            "removed": []}


def cmd_program(args):
    proposed = radio_io.radio_from_csv(args.proposed)
    prf = proposed.get_features()
    dst, is_hardware, label = _open_destination(args)

    # Build the write set through the safety gate. Any incompatible channel
    # aborts the whole run before anything is written.
    plan, failures = [], []
    lo, hi = prf.memory_bounds
    for i in range(lo, hi + 1):
        m = proposed.get_memory(i)
        if m.empty:
            continue
        try:
            plan.append(import_logic.import_mem(dst, prf, m))
        except import_logic.DestNotCompatible as e:
            failures.append({"number": m.number, "reason": str(e)})

    if failures:
        raise CliError(
            "%d channel(s) rejected by %s" % (len(failures), label),
            code="validation", exit_code=EXIT_VALIDATION, details=failures)

    diff = _diff(dst, plan)

    if args.dry_run or not args.confirm:
        return {"dry_run": True, "would_write": len(plan), "diff": diff,
                "backup": None,
                "note": "re-run with --confirm to write"}

    # Back up the destination's current state before the first write.
    backup = None
    if not args.no_backup:
        backup = args.backup or radio_io.backup_name(label, args.when)
        try:
            dst.save_mmap(backup)
        except Exception as e:
            raise CliError("backup failed, aborting before write: %s" % e,
                           code="hardware", exit_code=EXIT_HARDWARE)

    try:
        for dmem in plan:
            dst.set_memory(dmem)
        if is_hardware and isinstance(dst, chirp_common.CloneModeRadio):
            # Open the port only now, for the write: a single upload-only
            # session the radio's clone protocol accepts (see
            # _open_destination for why we don't sync_in first).
            dst.set_pipe(radio_io.open_serial(args.port, dst.BAUD_RATE))
            dst.sync_out()
        elif not is_hardware:
            dst.save_mmap(args.current)     # persist edits back to the image
    except Exception as e:
        raise CliError("write failed: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)

    return {"written": len(plan), "backup": backup, "diff": diff}
