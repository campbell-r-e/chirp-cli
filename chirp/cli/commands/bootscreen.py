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

"""``warble bootscreen`` -- upload a boot-screen image (BF5RM family).

Reuses the driver's own boot-screen code: any image is auto-scaled to the
radio's display size and packed to RGB565 by ``_bs_image_to_rgb565``, then
pushed with ``_upload_boot_screen``. No new radio logic lives here -- this only
exposes the existing driver capability as a CLI verb. Dry-run (the default)
validates and scales the image offline; ``--confirm`` performs the write.
"""

import logging
import os
import sys

from chirp import errors
from chirp.cli import radio_io
from chirp.cli.output import (
    CliError, EXIT_USAGE, EXIT_HARDWARE, EXIT_NOTFOUND)

LOG = logging.getLogger("warble")


def register(sub):
    p = sub.add_parser("bootscreen",
                       help="Upload a boot-screen image (BF5RM family)")
    ps = p.add_subparsers(dest="subcommand", required=True)

    up = ps.add_parser("upload", help="Upload a boot-screen image")
    up.add_argument("--radio", required=True, help="Radio model")
    up.add_argument("--port", required=True, help="Serial port")
    up.add_argument("--image", required=True,
                    help="Image file (bmp/png/jpg); auto-scaled to fit")
    up.add_argument("--confirm", action="store_true",
                    help="Required to actually write to the radio")
    up.set_defaults(func=cmd_upload, command_path="bootscreen.upload")

    inf = ps.add_parser("info",
                        help="Report boot-screen support for a model")
    inf.add_argument("--radio", required=True, help="Radio model")
    inf.set_defaults(func=cmd_info, command_path="bootscreen.info")


def _bootscreen_api(rclass):
    """Return the driver's boot-screen hooks if ``rclass`` supports them.

    Returns a dict with ``convert``, ``upload``, ``width``, ``height`` or None.
    Capability lives in the BF5RM driver family; detect it generically via the
    driver module rather than hard-coding a model list.
    """
    mod = sys.modules.get(rclass.__module__)
    if not mod:
        return None
    convert = getattr(mod, "_bs_image_to_rgb565", None)
    upload = getattr(mod, "_upload_boot_screen", None)
    family = getattr(mod, "BF5RM", None)
    if not (convert and upload and family and issubclass(rclass, family)):
        return None
    return {"convert": convert, "upload": upload,
            "width": getattr(mod, "_BS_WIDTH", None),
            "height": getattr(mod, "_BS_HEIGHT", None)}


def cmd_info(args):
    rclass = radio_io.resolve_radio_class(args.radio)
    api = _bootscreen_api(rclass)
    if not api:
        return {"radio": args.radio, "boot_screen": False}
    return {"radio": args.radio, "boot_screen": True,
            "target_size": {"width": api["width"], "height": api["height"]},
            "formats": ["bmp", "png", "jpg"]}


def cmd_upload(args):
    rclass = radio_io.resolve_radio_class(args.radio)
    api = _bootscreen_api(rclass)
    if not api:
        raise CliError(
            "%s does not support boot-screen upload (supported: the Baofeng "
            "5RM / K5-Plus / UV-5RM Plus / AR-5RM family)" % args.radio,
            code="not_found", exit_code=EXIT_NOTFOUND)

    if not os.path.exists(args.image):
        raise CliError("image file %r does not exist" % args.image,
                       code="not_found", exit_code=EXIT_NOTFOUND)

    # Convert + auto-scale offline first, so a bad or unsupported image fails
    # before we ever open the serial port (mirrors the driver's own
    # validate-before-upload behavior).
    try:
        img_data = api["convert"](args.image)
    except errors.RadioError as e:
        raise CliError(str(e), code="usage", exit_code=EXIT_USAGE)
    except Exception as e:
        raise CliError("cannot process image %r: %s" % (args.image, e),
                       code="usage", exit_code=EXIT_USAGE)

    summary = {"radio": args.radio, "image": args.image,
               "target_size": {"width": api["width"],
                               "height": api["height"]},
               "bytes": len(img_data)}

    if not args.confirm:
        summary["dry_run"] = True
        summary["note"] = ("image is valid and scaled; re-run with --confirm "
                           "to upload")
        return summary

    pipe = radio_io.open_serial(args.port, rclass.BAUD_RATE)
    radio = rclass(pipe)
    if not args.json:
        radio.status_fn = lambda s: LOG.info("%s", s)
    try:
        api["upload"](radio, img_data)
    except errors.RadioError as e:
        raise CliError("boot-screen upload failed: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    except Exception as e:
        raise CliError("boot-screen upload failed: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    finally:
        try:
            radio.pipe.reset_input_buffer()
        except Exception:
            pass
        radio_io.close_serial(pipe)

    summary["uploaded"] = True
    return summary
