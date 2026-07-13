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

"""``chirpcli upload`` -- advanced raw image upload.

This bypasses the per-channel safety gate: it pushes a whole image straight to
the radio. Prefer ``chirpcli program`` for channel edits; use this only to
restore a known-good backup. Requires ``--confirm``.
"""

from chirp import chirp_common
from chirp.cli import radio_io
from chirp.cli.output import CliError, EXIT_HARDWARE, EXIT_USAGE


def register(sub):
    p = sub.add_parser(
        "upload",
        help="Advanced: push a raw .img to a radio (bypasses safety gate)")
    p.add_argument("--radio", required=True, help="Radio model")
    p.add_argument("--port", required=True, help="Serial port")
    p.add_argument("-i", "--image", required=True, help="Source .img path")
    p.add_argument("--confirm", action="store_true",
                   help="Required to actually write to the radio")
    p.set_defaults(func=cmd_upload, command_path="upload")


def cmd_upload(args):
    rclass = radio_io.resolve_radio_class(args.radio)
    if not issubclass(rclass, chirp_common.CloneModeRadio):
        raise CliError("%s is not a clone-mode radio" % args.radio,
                       code="hardware", exit_code=EXIT_HARDWARE)
    if not args.confirm:
        return {"dry_run": True, "image": args.image, "radio": args.radio,
                "note": "re-run with --confirm to write the image"}

    radio = rclass(radio_io.open_serial(args.port, rclass.BAUD_RATE))
    try:
        radio.load_mmap(args.image)
    except Exception as e:
        raise CliError("cannot load image %r: %s" % (args.image, e),
                       code="usage", exit_code=EXIT_USAGE)
    try:
        radio.sync_out()
    except Exception as e:
        raise CliError("upload failed: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    return {"uploaded": True, "image": args.image, "radio": args.radio}
