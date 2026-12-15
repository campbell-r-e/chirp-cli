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

"""Read a radio back after a write and confirm the write landed.

After a successful ``sync_out`` the radio is read in a NEW serial session
into a fresh radio instance, and each written slot is compared with what was
sent (only the channel fields in ``FIELDS``; special or extra memories,
settings and bank data are not compared). Both sides are read through the
driver (``get_memory``), so driver normalization (name truncation, tone
rounding) applies equally to both.

The result is a ``verify`` dict::

    {"status": "ok" | "mismatch" | "unreadable" | "skipped",
     "checked": N, "mismatches": [{"slot", "field", "wrote", "read"}]}

``unreadable`` means the read-back session itself failed (some radios, such
as the UV17Pro/5RM family, may need a power cycle between sessions). The
write is still done; the caller reports a warning, not an error. An
unexpected exception while comparing (for example an odd driver attribute)
is reported the same way.

Never prints; never raises for a failed read-back.
"""

import logging

from chirp.cli import radio_io

LOG = logging.getLogger("warble.verify")

FIELDS = ("freq", "duplex", "offset", "tmode", "rtone", "ctone", "dtcs",
          "dtcs_polarity", "cross_mode", "mode", "name", "skip", "power",
          "empty")

_MISSING = object()


def skipped(reason):
    return {"status": "skipped", "checked": 0, "mismatches": [],
            "reason": reason}


def _plain(value):
    """A JSON-safe rendering of a memory field value."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _get(radio, slot):
    """Return (memory, error-string)."""
    try:
        return radio.get_memory(slot), None
    except Exception as e:
        return None, str(e)


def compare_slot(expected, actual, slot):
    """Return the mismatches for one slot of two radios."""
    wmem, werr = _get(expected, slot)
    rmem, rerr = _get(actual, slot)
    if werr is not None or rerr is not None:
        if werr == rerr:
            return []
        return [{"slot": slot, "field": "get_memory",
                 "wrote": werr or "readable", "read": rerr or "readable"}]
    if bool(wmem.empty) != bool(rmem.empty):
        return [{"slot": slot, "field": "empty", "wrote": bool(wmem.empty),
                 "read": bool(rmem.empty)}]
    if wmem.empty:
        return []
    out = []
    for field in FIELDS:
        if field == "empty":
            continue
        wrote = getattr(wmem, field, _MISSING)
        read = getattr(rmem, field, _MISSING)
        if wrote is _MISSING or read is _MISSING:
            continue            # the driver does not report this field
        if wrote != read:
            out.append({"slot": slot, "field": field,
                        "wrote": _plain(wrote), "read": _plain(read)})
    return out


def all_slots(radio):
    lo, hi = radio.get_features().memory_bounds
    return list(range(lo, hi + 1))


def readback(expected, slots, port):
    """Read the radio back over ``port`` and compare ``slots``.

    :param expected: the radio object holding what was written
    :param slots: memory numbers to compare
    :param port: serial port; a NEW session is opened and always closed
    """
    rclass = type(expected)
    try:
        pipe = radio_io.open_serial(port, rclass.BAUD_RATE)
    except Exception as e:
        return _unreadable(e)
    try:
        try:
            actual = rclass(pipe)
            actual.sync_in()
        except Exception as e:
            return _unreadable(e)
        mismatches = []
        try:
            for slot in slots:
                mismatches.extend(compare_slot(expected, actual, slot))
        except Exception as e:
            # The write already happened; never surface a traceback now.
            # A difference already found is still a mismatch: never let a
            # later compare error downgrade it to a warning.
            if mismatches:
                message = getattr(e, "message", None) or str(e)
                LOG.warning("read-back compare stopped early: %s", message)
                return {"status": "mismatch", "checked": len(slots),
                        "mismatches": mismatches, "error": message}
            return _unreadable(e)
    finally:
        radio_io.close_serial(pipe)
    return {"status": "mismatch" if mismatches else "ok",
            "checked": len(slots), "mismatches": mismatches}


def _unreadable(err):
    message = getattr(err, "message", None) or str(err)
    LOG.warning("read-back failed: %s", message)
    return {"status": "unreadable", "checked": 0, "mismatches": [],
            "error": message,
            "warning": ("the write completed, but the radio could not be "
                        "read back to confirm it (%s). Power-cycle the "
                        "radio, then run `download` to confirm the "
                        "contents" % message)}


def mismatch_details(verify):
    """Error details for a mismatch: one item per differing field."""
    return [dict(m, number=m["slot"],
                 reason="%s: wrote %r, read back %r" % (
                     m["field"], m["wrote"], m["read"]))
            for m in verify["mismatches"]]
