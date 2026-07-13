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

"""``chirpcli query repeaterbook`` -- fetch repeater listings into a CSV.

Drives ``chirp.sources.repeaterbook`` directly (the GUI's QueryThread does the
same, minus wx). Harvests the resulting Memory objects into a generic-CSV
container and saves it.
"""

from chirp import chirp_common
from chirp.drivers import generic_csv
from chirp.sources import base, repeaterbook
from chirp.cli import bandmap
from chirp.cli.output import (
    CliError, EXIT_USAGE, EXIT_NETWORK, EXIT_NOTFOUND)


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


def _validate_geo(args):
    if args.lat is not None and not (-90.0 <= args.lat <= 90.0):
        raise CliError("latitude must be between -90 and 90",
                       code="usage", exit_code=EXIT_USAGE)
    if args.lon is not None and not (-180.0 <= args.lon <= 180.0):
        raise CliError("longitude must be between -180 and 180",
                       code="usage", exit_code=EXIT_USAGE)
    if args.dist is not None and not (0 <= args.dist <= 7000):
        raise CliError("distance must be between 0 and 7000 km",
                       code="usage", exit_code=EXIT_USAGE)


def _validate_place(args):
    if args.country not in repeaterbook.COUNTRIES:
        raise CliError("unknown country %r" % args.country,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    states = repeaterbook.STATES.get(args.country)
    if states is not None and args.state not in states:
        raise CliError(
            "unknown state %r for %s" % (args.state, args.country),
            code="not_found", exit_code=EXIT_NOTFOUND)


def cmd_repeaterbook(args):
    _validate_geo(args)
    _validate_place(args)

    modes = [m.strip().upper() for m in (args.modes or "").split(",")
             if m.strip()] or list(repeaterbook.MODES)

    params = {
        "country": args.country,
        "state": args.state,
        "lat": args.lat,
        "lon": args.lon,
        "dist": args.dist,
        "filter": args.filter or "",
        "bands": bandmap.parse_bands(args.bands),
        "modes": modes,
        "service": "gmrs" if args.service == "gmrs" else "",
        "service_display": args.service.title(),
        "fmconv": args.fm_convert,
        "openonly": args.open_only,
        "cached": bool(args.lat and args.lon and args.dist),
    }

    radio = repeaterbook.RepeaterBook()
    status = base.QueryStatus()
    try:
        # do_fetch pops keys off params, so hand it a disposable copy.
        radio.do_fetch(status, dict(params))
    except CliError:
        raise
    except Exception as e:
        raise CliError("repeaterbook query failed: %s" % e,
                       code="network", exit_code=EXIT_NETWORK)

    lo, hi = radio.get_features().memory_bounds
    out = generic_csv.CSVRadio(None)
    out.clear()
    # Number of columns the generic-CSV writer expects per row.
    ncols = len(chirp_common.Memory.CSV_FORMAT)
    count = 0
    skipped = []
    for i in range(lo, hi + 1):
        mem = radio.get_memory(i)
        if mem.empty:
            continue
        # Guard round-trip integrity: some memory subclasses (notably
        # DVMemory / D-STAR) serialize to a legacy column count that the
        # generic-CSV reader rejects. Skip and report rather than write a
        # file that won't reload.
        if len(mem.to_csv()) != ncols:
            skipped.append({"name": mem.name, "mode": mem.mode,
                            "freq": mem.freq,
                            "reason": "not representable in generic CSV"})
            continue
        mem.number = count
        out.set_memory(mem)
        count += 1
    out.save(args.output)

    return {"output": args.output, "count": count,
            "skipped": len(skipped), "skipped_channels": skipped,
            "country": args.country, "state": args.state,
            "service": args.service, "modes": modes}
