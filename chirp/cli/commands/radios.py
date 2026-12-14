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

"""``warble radios`` -- list supported models; detect a radio's variant."""

from chirp import directory
from chirp.cli import radio_io
from chirp.cli.output import CliError, EXIT_HARDWARE


def register(sub):
    p = sub.add_parser("radios", help="List models / detect a radio")
    ps = p.add_subparsers(dest="subcommand", required=True)

    lp = ps.add_parser("list", help="List supported radio models")
    lp.add_argument("--vendor", help="Filter by vendor/model prefix")
    lp.set_defaults(func=cmd_list, command_path="radios.list")

    # Detection resolves the exact variant within a driver family. The engine
    # has no global "what radio is this" probe; you name the family (--radio)
    # and its manager class talks to the radio to pin down the exact sub-model.
    dp = ps.add_parser(
        "detect",
        help="Resolve the exact variant of a connected radio family")
    dp.add_argument("--radio", required=True,
                    help="Candidate model / driver family to probe")
    dp.add_argument("--port", required=True, help="Serial port")
    dp.set_defaults(func=cmd_detect, command_path="radios.detect")


def cmd_list(args):
    names = sorted(directory.DRV_TO_RADIO.keys())
    if args.vendor:
        v = args.vendor.lower()
        names = [n for n in names if n.lower().startswith(v)]
    return {"radios": names, "count": len(names)}


def cmd_detect(args):
    rclass = radio_io.resolve_radio_class(args.radio)
    s = radio_io.open_serial(args.port, getattr(rclass, "BAUD_RATE", 9600))
    try:
        detected = rclass.detect_from_serial(s)
    except NotImplementedError:
        raise CliError(
            "%s does not support serial detection (use it directly with "
            "`download`/`program`)" % args.radio,
            code="hardware", exit_code=EXIT_HARDWARE)
    except Exception as e:
        raise CliError("could not detect radio: %s" % e,
                       code="hardware", exit_code=EXIT_HARDWARE)
    finally:
        try:
            s.close()
        except Exception:
            pass
    dcls = detected if isinstance(detected, type) else type(detected)
    try:
        ident = directory.get_driver(dcls)
    except Exception:
        ident = None
    return {"model": ident,
            "class": dcls.__name__,
            "vendor": getattr(dcls, "VENDOR", None),
            "model_name": getattr(dcls, "MODEL", None)}
