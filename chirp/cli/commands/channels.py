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

"""``chirpcli channels`` -- edit/validate channel CSVs. (Phase 3)"""

from chirp.cli.output import CliError, EXIT_USAGE


def register(sub):
    p = sub.add_parser("channels", help="List/edit/validate channel CSVs")
    ps = p.add_subparsers(dest="subcommand", required=True)
    lp = ps.add_parser("list", help="List channels in a CSV/img")
    lp.add_argument("file", help="CSV or .img file")
    lp.set_defaults(func=_todo, command_path="channels.list")


def _todo(args):
    raise CliError("channels is not implemented yet (phase 3)",
                   code="usage", exit_code=EXIT_USAGE)
