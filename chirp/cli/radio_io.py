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

"""Turn CLI inputs into radio objects and back them up.

Central place to open radios from an image, a serial port, or a CSV, reusing
the exact serial pattern from ``chirp/cli/main.py``.
"""

import datetime
import logging
import os
import tempfile

import serial

from chirp import directory, chirp_common, errors
from chirp.cli.output import (
    CliError, EXIT_NOTFOUND, EXIT_HARDWARE, EXIT_USAGE)

LOG = logging.getLogger("warble.radio_io")


def _attach_log(pipe):
    """Ensure the serial pipe has a ``log(message)`` method.

    Some drivers (e.g. the baofeng_uv17Pro family used by the UV-5RM) call
    ``radio.pipe.log(...)`` to annotate a serial trace. The GUI always wraps
    its port in ``chirp.serialtrace.SerialTrace``, whose ``log`` is a
    no-op when no trace file is active, so those calls are safe there. The CLI
    opens a bare ``serial.Serial``, which has no ``log`` -- provide one here
    (routing to the debug log) so the same drivers work headless, without
    importing anything from the wx GUI.
    """
    if not hasattr(pipe, "log"):
        pipe.log = lambda message: LOG.debug("serial: %s", message)
    return pipe


def resolve_radio_class(model):
    """Look up a driver class by its identification string.

    An unknown model is ``not_found``; anything else going wrong in the
    lookup is a driver problem and surfaces as ``internal`` with its message.
    """
    if model not in directory.DRV_TO_RADIO:
        raise CliError(
            "unknown radio model %r (see `warble radios list`)" % model,
            code="not_found", exit_code=EXIT_NOTFOUND)
    try:
        return directory.get_radio(model)
    except Exception as e:
        LOG.exception("driver lookup failed for %r", model)
        raise CliError("cannot load the driver for %r: %s" % (model, e),
                       code="internal")


def open_serial(port, baud):
    """Open a serial port (or a serial-over-URL), mirroring main.py."""
    try:
        if "://" in port:
            s = serial.serial_for_url(port, do_not_open=True)
            s.timeout = 0.5
            s.baudrate = baud
            s.open()
        else:
            s = serial.Serial(port=port, baudrate=baud, timeout=0.5)
        return _attach_log(s)
    except Exception as e:
        raise CliError("cannot open serial port %r: %s" % (port, e),
                       code="hardware", exit_code=EXIT_HARDWARE)


def radio_from_image(path):
    """Auto-detect and load a radio from a saved .img file."""
    if not os.path.exists(path):
        raise CliError("image file %r does not exist" % path,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    try:
        return directory.get_radio_by_image(path)
    except (errors.ImageDetectFailed, errors.InvalidDataError) as e:
        raise CliError("%r is not a recognized radio image: %s" % (path, e),
                       code="usage", exit_code=EXIT_USAGE)


def radio_from_csv(path):
    """Load a generic-CSV radio container from a file path."""
    if not os.path.exists(path):
        raise CliError("CSV file %r does not exist" % path,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    from chirp.drivers import generic_csv
    try:
        return generic_csv.CSVRadio(path)
    except (errors.InvalidDataError, errors.ImageDetectFailed,
            UnicodeDecodeError) as e:
        raise CliError("%r is not a valid channel CSV: %s" % (path, e),
                       code="usage", exit_code=EXIT_USAGE)


def download_image(model, port, dest_path, status_fn=None):
    """Clone a radio's image over serial and save it to ``dest_path``."""
    rclass = resolve_radio_class(model)
    if not issubclass(rclass, chirp_common.CloneModeRadio):
        raise CliError("%s is not a clone-mode radio" % model,
                       code="hardware", exit_code=EXIT_HARDWARE)
    # Refuse before touching the port: a download must never replace an
    # existing file (it may be the only restore point).
    require_new_file(dest_path)
    pipe = open_serial(port, rclass.BAUD_RATE)
    try:
        radio = rclass(pipe)
        if status_fn:
            radio.status_fn = status_fn
        try:
            radio.sync_in()
            radio.save_mmap(dest_path)
        except Exception as e:
            raise CliError("download failed: %s" % e,
                           code="hardware", exit_code=EXIT_HARDWARE)
    finally:
        close_serial(pipe)
    return radio


def close_serial(pipe):
    """Close a serial pipe, ignoring errors from an already-dead port."""
    try:
        pipe.close()
    except Exception as e:
        LOG.debug("error closing serial port: %s", e)


def require_new_file(path):
    """Refuse to overwrite an existing file (backups are restore points)."""
    if os.path.lexists(path):
        raise CliError(
            "refusing to overwrite existing file %r; choose a new name" % path,
            code="usage", exit_code=EXIT_USAGE,
            details=[{"path": path}])


def require_image_matches(rclass, image_path):
    """Load ``image_path`` and verify it belongs to the radio ``rclass``.

    Returns the loaded radio. A mismatched image would push the wrong (and
    possibly out-of-band) memory layout to the radio, so callers must do this
    before opening a serial port.
    """
    radio = radio_from_image(image_path)
    if not isinstance(radio, rclass):
        raise CliError(
            "image is %s, not the requested radio %s" % (
                radio.__class__.__name__, rclass.__name__),
            code="usage", exit_code=EXIT_USAGE)
    return radio


def save_image_atomic(radio, path, overwrite=True):
    """Save ``radio`` to ``path`` without ever truncating the original.

    Writes a temp file in the same directory, fsyncs it, then moves it into
    place, so a failure leaves the old image intact. A symlinked ``path`` is
    written through to its target. With ``overwrite=False`` (backups), an
    existing ``path`` is never replaced, even if it appears after a
    :func:`require_new_file` check.
    """
    path = os.path.realpath(path)
    directory_name = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".warble-", suffix=".tmp",
                               dir=directory_name)
    os.close(fd)
    try:
        radio.save_mmap(tmp)
        # Windows refuses fsync on a read-only handle, so open for update.
        with open(tmp, "r+b") as f:
            os.fsync(f.fileno())
        if overwrite:
            if os.path.exists(path):
                os.chmod(tmp, os.stat(path).st_mode & 0o7777)
            os.replace(tmp, path)
        else:
            _place_new_file(tmp, path)
    except CliError:
        raise
    except Exception as e:
        raise CliError("cannot save image %r (original left intact): %s" % (
            path, e), code="hardware", exit_code=EXIT_HARDWARE)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _place_new_file(tmp, path):
    """Move ``tmp`` to ``path`` only if ``path`` does not exist yet."""
    try:
        # A hard link fails atomically if the name is already taken.
        os.link(tmp, path)
    except FileExistsError:
        require_new_file(path)
        raise
    except OSError:
        # Filesystems without hard links (e.g. FAT): check, then rename.
        require_new_file(path)
        os.replace(tmp, path)


def backup_timestamp(now=None):
    """Filename-safe UTC timestamp to the second, e.g. 2026-12-14T153000Z."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H%M%SZ")


def backup_name(model, when_iso):
    """Build a deterministic backup filename.

    ``when_iso`` is passed in (not read from the clock here) so workflow runs
    are reproducible; callers default it to :func:`backup_timestamp`.
    """
    safe = model.replace("/", "_").replace(" ", "_")
    return "warble-backup-%s-%s.img" % (safe, when_iso.replace(":", ""))
