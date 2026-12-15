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

"""``warble query repeaterbook`` -- fetch repeater listings into a CSV.

Thin argparse shell over :mod:`chirp.services.query`: parse flags, call the
headless operation, and map any service error onto the CLI's exit-code
contract. All the query logic (validation, the do_fetch param schema, the
memory-harvest/skip rules) lives in the service so the GUI shares it.
"""

import sys

from chirp.services import bands, errors
from chirp.services import indianahamradio as iha_svc
from chirp.services import query as query_svc
from chirp.cli import output


def register(sub):
    p = sub.add_parser("query", help="Query online repeater sources -> CSV")
    ps = p.add_subparsers(dest="subcommand", required=True)

    rb = ps.add_parser("repeaterbook", help="Query RepeaterBook")
    rb.add_argument("--country", default="United States",
                    help="Country (default: United States)")
    rb.add_argument("--state", required=True,
                    help="State/province (required for US/CA/MX proximity)")
    rb.add_argument("--lat", type=float, help="Latitude for proximity sort")
    rb.add_argument("--lon", type=float, help="Longitude for proximity sort")
    rb.add_argument("--dist", type=int,
                    help="Max distance in km from lat/lon")
    rb.add_argument("--bands", help="Comma list, e.g. 2m,70cm")
    rb.add_argument("--modes", help="Comma list, e.g. FM,DMR")
    rb.add_argument("--service", choices=("amateur", "gmrs"),
                    default="amateur", help="Service (default: amateur)")
    rb.add_argument("--filter", help="Free-text filter on repeater fields")
    rb.add_argument("--open-only", action="store_true",
                    help="Only OPEN repeaters")
    rb.add_argument("--fm-convert", action="store_true",
                    help="Convert non-FM repeaters to FM where possible")
    rb.add_argument("-o", "--output", required=True, help="Output CSV path")
    rb.set_defaults(func=cmd_repeaterbook, command_path="query.repeaterbook")

    ih = ps.add_parser("indianahamradio",
                       help="Query indianahamradio.com (Indiana)")
    ih.add_argument("--county",
                    help="One Indiana county (default: statewide)")
    ih.add_argument("--bands", "--band", dest="bands",
                    help="Comma list, e.g. 2m,70cm")
    ih.add_argument("--modes", help="Comma list of FM,DMR,DN,DV")
    ih.add_argument("--confirmed-only", action="store_true",
                    help="Only machines a club's own page confirms")
    ih.add_argument("-o", "--output", required=True, help="Output CSV path")
    ih.set_defaults(func=cmd_indianahamradio,
                    command_path="query.indianahamradio")


def cmd_repeaterbook(args):
    modes = [m.strip().upper() for m in (args.modes or "").split(",")
             if m.strip()]
    try:
        return query_svc.repeaterbook_to_csv(
            country=args.country,
            state=args.state,
            output=args.output,
            lat=args.lat,
            lon=args.lon,
            dist=args.dist,
            bands=bands.parse_bands(args.bands),
            modes=modes,
            service="gmrs" if args.service == "gmrs" else "",
            service_display=args.service.title(),
            filter=args.filter,
            fmconv=args.fm_convert,
            openonly=args.open_only)
    except errors.ServiceError as e:
        raise output.cli_error(e)


def cmd_indianahamradio(args):
    modes = [m.strip().upper() for m in (args.modes or "").split(",")
             if m.strip()]
    try:
        result = iha_svc.indianahamradio_to_csv(
            output=args.output,
            county=args.county,
            bands=bands.parse_bands(args.bands),
            modes=modes,
            confirmed_only=args.confirmed_only)
    except errors.ServiceError as e:
        raise output.cli_error(e)
    if result.get("stale") and not args.json:
        print("warning: indianahamradio.com could not be read (%s); used "
              "data cached %s hours ago" % (
                  result["stale_reason"], result["cache_age_hours"]),
              file=sys.stderr)
    return result
