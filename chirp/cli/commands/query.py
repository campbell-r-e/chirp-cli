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

"""``chirpcli query`` -- fetch repeater listings into a CSV. (Phase 2)"""

from chirp.cli.output import CliError, EXIT_USAGE


def register(sub):
    p = sub.add_parser("query", help="Query online repeater sources -> CSV")
    ps = p.add_subparsers(dest="subcommand", required=True)
    rb = ps.add_parser("repeaterbook", help="Query RepeaterBook")
    rb.add_argument("-o", "--output", required=True, help="Output CSV path")
    rb.set_defaults(func=cmd_repeaterbook, command_path="query.repeaterbook")


def cmd_repeaterbook(args):
    raise CliError("query is not implemented yet (phase 2)",
                   code="usage", exit_code=EXIT_USAGE)
