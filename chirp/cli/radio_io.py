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

import logging
import os

import serial

from chirp import directory, chirp_common
from chirp.cli.output import CliError, EXIT_NOTFOUND, EXIT_HARDWARE

LOG = logging.getLogger("chirpcli.radio_io")


def _attach_log(pipe):
    """Ensure the serial pipe has a ``log(message)`` method.

    Some drivers (e.g. the baofeng_uv17Pro family used by the UV-5RM) call
    ``radio.pipe.log(...)`` to annotate a serial trace. The GUI always wraps
    its port in ``chirp.wxui.serialtrace.SerialTrace``, whose ``log`` is a
    no-op when no trace file is active, so those calls are safe there. The CLI
    opens a bare ``serial.Serial``, which has no ``log`` -- provide one here
    (routing to the debug log) so the same drivers work headless, without
    importing anything from the wx GUI.
    """
    if not hasattr(pipe, "log"):
        pipe.log = lambda message: LOG.debug("serial: %s", message)
    return pipe


def resolve_radio_class(model):
    """Look up a driver class by its identification string."""
    try:
        return directory.get_radio(model)
    except Exception:
        raise CliError(
            "unknown radio model %r (see `chirpcli radios list`)" % model,
            code="not_found", exit_code=EXIT_NOTFOUND)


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
    return directory.get_radio_by_image(path)


def radio_from_csv(path):
    """Load a generic-CSV radio container from a file path."""
    if not os.path.exists(path):
        raise CliError("CSV file %r does not exist" % path,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    from chirp.drivers import generic_csv
    return generic_csv.CSVRadio(path)


def download_image(model, port, dest_path, status_fn=None):
    """Clone a radio's image over serial and save it to ``dest_path``."""
    rclass = resolve_radio_class(model)
    if not issubclass(rclass, chirp_common.CloneModeRadio):
        raise CliError("%s is not a clone-mode radio" % model,
                       code="hardware", exit_code=EXIT_HARDWARE)
    radio = rclass(open_serial(port, rclass.BAUD_RATE))
    if status_fn:
        radio.status_fn = status_fn
    try:
        radio.sync_in()
        radio.save_mmap(dest_path)
    except Exception as e:
        raise CliError("download failed: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    return radio


def backup_name(model, when_iso):
    """Build a deterministic backup filename.

    ``when_iso`` is passed in (not read from the clock) so workflow runs are
    reproducible.
    """
    safe = model.replace("/", "_").replace(" ", "_")
    return "chirpcli-backup-%s-%s.img" % (safe, when_iso.replace(":", ""))
