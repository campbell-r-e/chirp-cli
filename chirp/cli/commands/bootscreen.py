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

import importlib
import logging
import os

from chirp import errors
from chirp.cli import radio_io
from chirp.cli.output import CliError
from chirp.services import verify as verify_service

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


# The driver modules that implement boot-screen upload, and the names warble
# relies on in them. Each name is looked up explicitly so an upstream rename
# fails loudly instead of looking like an unsupported model.
_DRIVER_MODULES = ("chirp.drivers.baofeng_uv17Pro",)
_FAMILY_NAME = "BF5RM"
_API_NAMES = {"convert": "_bs_image_to_rgb565",
              "upload": "_upload_boot_screen",
              "width": "_BS_WIDTH",
              "height": "_BS_HEIGHT"}


def _broken(rclass, name):
    return CliError(
        "boot-screen support is broken for %s: %s missing" % (
            rclass.MODEL, name), code="internal")


def _bootscreen_api(rclass):
    """Return the driver's boot-screen hooks if ``rclass`` supports them.

    Returns a dict with ``convert``, ``upload``, ``width``, ``height`` or None
    when the model simply has no boot-screen support. If a known driver module
    no longer exposes a name warble needs, raises an internal :class:`CliError`
    instead -- that is a bug, not an unsupported model.
    """
    for modname in _DRIVER_MODULES:
        try:
            mod = importlib.import_module(modname)
        except ImportError:
            raise _broken(rclass, modname)
        family = getattr(mod, _FAMILY_NAME, None)
        if family is None:
            raise _broken(rclass, _FAMILY_NAME)
        if not issubclass(rclass, family):
            continue
        api = {}
        for key, name in _API_NAMES.items():
            if not hasattr(mod, name):
                raise _broken(rclass, name)
            api[key] = getattr(mod, name)
        return api
    return None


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
            code="not_found")

    if not os.path.exists(args.image):
        raise CliError("image file %r does not exist" % args.image,
                       code="not_found")

    # Convert + auto-scale offline first, so a bad or unsupported image fails
    # before we ever open the serial port (mirrors the driver's own
    # validate-before-upload behavior).
    try:
        img_data = api["convert"](args.image)
    except errors.RadioError as e:
        raise CliError(str(e), code="usage")
    except Exception as e:
        raise CliError("cannot process image %r: %s" % (args.image, e),
                       code="usage")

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
    except Exception as e:
        raise CliError("boot-screen upload failed: %s" % e,
                       code="hardware")
    finally:
        try:
            radio.pipe.reset_input_buffer()
        except Exception:
            pass
        radio_io.close_serial(pipe)

    summary["uploaded"] = True
    # The driver can only send a boot screen, not read one back.
    summary["verify"] = verify_service.skipped(
        "radio cannot read back boot screen")
    return summary
