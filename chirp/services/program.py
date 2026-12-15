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

"""The safe channel write pipeline.

The heart of the safety model:

- Nothing is written unless the caller confirms (dry-run is the default).
- Every proposed channel routes through ``import_logic.import_mem``; if any
  channel is incompatible with the destination, the whole run aborts and
  nothing is written.
- A backup of the destination's current state is taken before the first write
  (unless the caller opts out). On a hardware write that backup is a copy of
  the ``current`` image the caller supplied -- the radio is NOT read first.
- Writing to hardware with no backup needs a second, explicit
  acknowledgement, because there is then no restore point at all.

This module is UI-agnostic: it never prints and never touches argparse. It
raises :class:`~chirp.services.errors.ServiceError` subclasses, which a
frontend maps onto its own contract. Hardware and file I/O helpers still live
in :mod:`chirp.cli.radio_io`; their errors are translated here.
"""

import collections

from chirp import chirp_common, errors, import_logic
from chirp.cli import radio_io
from chirp.cli.output import CliError
from chirp.services import errors as service_errors
from chirp.services import verify as verify_service

Destination = collections.namedtuple(
    "Destination", ["radio", "is_hardware", "label"])

PlanResult = collections.namedtuple(
    "PlanResult", ["plan", "results", "failures"])

_ERROR_CLASSES = {cls.code: cls for cls in (
    service_errors.UsageError, service_errors.ValidationError,
    service_errors.HardwareError, service_errors.NetworkError,
    service_errors.NotFoundError, service_errors.InternalError)}


def from_cli_error(err, message=None):
    """Translate a :class:`CliError` from the I/O helpers to a ServiceError."""
    cls = _ERROR_CLASSES.get(err.code, service_errors.ServiceError)
    out = cls(message if message is not None else err.message,
              details=err.details)
    out.code = err.code
    return out


def _io(func, *args, **kwargs):
    """Call an I/O helper, re-raising its CliError as a ServiceError."""
    try:
        return func(*args, **kwargs)
    except CliError as e:
        raise from_cli_error(e)


def iter_memories(radio):
    """Yield every non-empty memory of ``radio``, in channel order."""
    lo, hi = radio.get_features().memory_bounds
    for i in range(lo, hi + 1):
        mem = radio.get_memory(i)
        if not mem.empty:
            yield mem


def blank_destination(rclass):
    """Instantiate driver ``rclass`` with no image, every slot empty.

    For offline validation there is no current radio state. Rather than
    guessing from a memory map that does not exist, the destination is
    explicitly defined as a radio whose every slot is empty. The band, mode
    and tone checks (``validate_memory``) are unaffected; only the per-slot
    immutable-field policy has nothing to compare against.
    """
    try:
        radio = rclass(None)
    except Exception as e:
        raise service_errors.InternalError(
            "cannot instantiate %s for validation: %s" % (rclass.MODEL, e))

    def _empty_slot(number):
        mem = chirp_common.Memory()
        mem.number = number
        mem.empty = True
        return mem

    if not isinstance(radio, chirp_common.LiveRadio):
        radio.get_memory = _empty_slot
    return radio


def build_plan(dst, src_features, memories):
    """Run each source memory through the safety gate for ``dst``.

    Never raises for an incompatible channel; returns a :class:`PlanResult`
    with the compatible memories (``plan``), a per-channel report
    (``results``) and the rejections (``failures``).
    """
    plan, results, failures = [], [], []
    for mem in memories:
        try:
            plan.append(import_logic.import_mem(dst, src_features, mem))
            results.append({"number": mem.number, "ok": True})
        except import_logic.DestNotCompatible as e:
            results.append({"number": mem.number, "ok": False,
                            "reason": str(e)})
            failures.append({"number": mem.number, "reason": str(e)})
    return PlanResult(plan, results, failures)


def validate_channels(model, csv_path):
    """Check a channel CSV against a radio model, with nothing to write.

    Returns the same per-channel report ``program`` builds its plan from.
    """
    rclass = _io(radio_io.resolve_radio_class, model)
    dst = blank_destination(rclass)
    src = _io(radio_io.radio_from_csv, csv_path)
    return build_plan(dst, src.get_features(), iter_memories(src))


def open_destination(current, radio=None, port=None):
    """Return a :class:`Destination` for the write.

    For a hardware write we base the destination on the provided ``current``
    image rather than reading the live radio first. Clone-mode Baofengs (the
    baofeng_uv17Pro family: UV-5RM, etc.) cannot do a download immediately
    followed by an upload in one serial session -- the upload's re-ident
    returns "Unexpected response from radio". So we edit an image, then open
    the port only for ``sync_out`` (done later in :func:`program_channels`).
    The skill workflow downloads a fresh backup right before ``program``, so
    that image is the current radio state.
    """
    if port:
        if not radio:
            raise service_errors.UsageError("--radio is required with --port")
        rclass = _io(radio_io.resolve_radio_class, radio)
        if not issubclass(rclass, chirp_common.CloneModeRadio):
            raise service_errors.HardwareError(
                "%s is not a clone-mode radio; it cannot be written over a "
                "serial port" % radio)
        # Guard: the base image must be for the model we're about to write,
        # or we'd push a wrong (possibly out-of-band) layout to the radio.
        dst = _io(radio_io.require_image_matches, rclass, current)
        return Destination(dst, True, radio)
    dst = _io(radio_io.radio_from_image, current)
    label = radio or getattr(dst, "MODEL", None) or "image"
    return Destination(dst, False, label)


def diff_plan(dst, plan):
    """Classify each planned memory vs its current value on the destination."""
    added, changed, unchanged, unreadable = [], [], [], []
    for dmem in plan:
        try:
            cur = dst.get_memory(dmem.number)
        except (IndexError, errors.InvalidMemoryLocation,
                errors.InvalidDataError):
            # The slot cannot be read: say so, rather than claiming the
            # channel is new.
            unreadable.append(dmem.number)
            continue
        if cur is None or cur.empty:
            added.append(dmem.number)
        elif cur.to_csv() != dmem.to_csv():
            changed.append(dmem.number)
        else:
            unchanged.append(dmem.number)
    return {"added": added, "changed": changed, "unchanged": unchanged,
            "removed": [], "unreadable": unreadable}


def _take_backup(dst, label, backup_path, when):
    """Save a no-overwrite copy of the destination image; return its path."""
    path = backup_path or radio_io.backup_name(
        label, when or radio_io.backup_timestamp())
    _io(radio_io.require_new_file, path)
    try:
        radio_io.save_image_atomic(dst, path, overwrite=False)
    except CliError as e:
        raise from_cli_error(
            e, "backup failed, aborting before write: %s" % e.message)
    return path


def program_channels(current, proposed, *, radio=None, port=None,
                     confirm=False, dry_run=False, backup=True,
                     backup_path=None, when=None,
                     acknowledge_no_restore=False, verify=True):
    """Validate, diff, back up and write ``proposed`` channels.

    :param current: path of the current radio image
    :param proposed: path of the proposed channel CSV
    :param radio: model name (required with ``port``)
    :param port: serial port for a hardware write
    :param confirm: actually write (otherwise this is a dry run)
    :param backup: take a pre-write backup (``False`` skips it)
    :param backup_path: explicit backup path (never overwritten)
    :param when: timestamp for the default backup name
    :param acknowledge_no_restore: required to write hardware with no backup
    :param verify: after a hardware write, read the radio back and compare
        (image-file writes never read back)
    :returns: the result dict (dry-run preview or write summary)
    """
    if port and confirm and not dry_run and not backup \
            and not acknowledge_no_restore:
        raise service_errors.UsageError(
            "refusing to write to hardware with --no-backup: there would be "
            "no restore point if the write goes wrong. Re-run with the "
            "backup enabled, or add --i-understand-no-restore to proceed "
            "without one")

    src = _io(radio_io.radio_from_csv, proposed)
    dest = open_destination(current, radio, port)
    dst = dest.radio

    # Build the write set through the safety gate. Any incompatible channel
    # aborts the whole run before anything is written.
    planned = build_plan(dst, src.get_features(), iter_memories(src))
    if planned.failures:
        raise service_errors.ValidationError(
            "%d channel(s) rejected by %s" % (len(planned.failures),
                                              dest.label),
            details=planned.failures)
    plan = planned.plan
    diff = diff_plan(dst, plan)

    if dry_run or not confirm:
        return {"dry_run": True, "would_write": len(plan), "diff": diff,
                "backup": None, "backup_source": None,
                "note": "re-run with --confirm to write"}

    # Back up the destination's current state before the first write. This is
    # a copy of the ``current`` image the caller supplied, NOT a fresh read of
    # the radio (see open_destination).
    backup_file = None
    if backup:
        backup_file = _take_backup(dst, dest.label, backup_path, when)

    details = [{"backup": backup_file, "radio": dest.label, "port": port}]
    try:
        for dmem in plan:
            dst.set_memory(dmem)
    except Exception as e:
        raise service_errors.HardwareError(
            "write failed: %s" % e, details=details)
    verify_result = verify_service.skipped(
        "image file write; there is no radio to read back")
    if dest.is_hardware:
        _write_hardware(dst, port, details)
        if verify:
            verify_result = verify_service.readback(
                dst, [m.number for m in plan], port)
        else:
            verify_result = verify_service.skipped("--no-verify")
    else:
        # Persist edits back to the image, atomically.
        try:
            radio_io.save_image_atomic(dst, current)
        except CliError as e:
            err = from_cli_error(e)
            err.details = details
            raise err

    if verify_result["status"] == "mismatch":
        raise service_errors.HardwareError(
            "the write completed, but verification found %d difference(s) "
            "between what was written and what the radio holds. Do not "
            "assume the radio is programmed correctly; restore from the "
            "backup if needed" % len(verify_result["mismatches"]),
            details=details + verify_service.mismatch_details(
                verify_result))

    result = {"written": len(plan), "backup": backup_file, "diff": diff,
              "verify": verify_result}
    if verify_result["status"] == "unreadable":
        result["warning"] = verify_result["warning"]
    if backup_file:
        result["backup_source"] = "input_image"
        result["backup_note"] = (
            "the backup is a copy of the input image, not a fresh read of "
            "the radio")
    return result


def _write_hardware(dst, port, details):
    """Open the port only now, for one upload-only session.

    The radio's clone protocol accepts this (see :func:`open_destination` for
    why there is no ``sync_in`` first). The port is always closed.
    """
    try:
        pipe = radio_io.open_serial(port, dst.BAUD_RATE)
    except CliError as e:
        err = from_cli_error(e)
        err.details = details
        raise err
    try:
        dst.set_pipe(pipe)
        dst.sync_out()
    except Exception as e:
        raise service_errors.HardwareError(
            "write failed: %s" % e, details=details)
    finally:
        radio_io.close_serial(pipe)
