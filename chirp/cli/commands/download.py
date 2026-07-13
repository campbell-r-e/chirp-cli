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

"""``chirpcli download`` -- clone a radio's image to a file (backup)."""

import logging

from chirp.cli import radio_io

LOG = logging.getLogger("chirpcli")


def register(sub):
    p = sub.add_parser("download", help="Download (back up) a radio image")
    p.add_argument("--radio", required=True, help="Radio model")
    p.add_argument("--port", required=True, help="Serial port")
    p.add_argument("-o", "--output", required=True, help="Output .img path")
    p.set_defaults(func=cmd_download, command_path="download")


def cmd_download(args):
    radio = radio_io.download_image(
        args.radio, args.port, args.output,
        status_fn=_maybe_progress(args))
    rf = radio.get_features()
    return {"model": args.radio, "output": args.output,
            "memory_bounds": list(rf.memory_bounds)}


def _maybe_progress(args):
    """Return a status callback for human mode; swallow progress in JSON."""
    if args.json:
        return None

    def _report(status):
        LOG.info("%s", status)
    return _report
