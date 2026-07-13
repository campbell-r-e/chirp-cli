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

"""``chirpcli program`` -- the safe channel write path. (Phase 4)"""

from chirp.cli.output import CliError, EXIT_USAGE


def register(sub):
    p = sub.add_parser("program", help="Safely program channels to a radio")
    p.add_argument("current", help="Current radio image (offline dry-run)")
    p.add_argument("proposed", help="Proposed channel list (CSV)")
    p.set_defaults(func=cmd_program, command_path="program")


def cmd_program(args):
    raise CliError("program is not implemented yet (phase 4)",
                   code="usage", exit_code=EXIT_USAGE)
