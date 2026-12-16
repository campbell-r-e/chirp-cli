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

"""``warble banner`` -- print the warble bird."""

import sys

from chirp.cli import banner


def register(sub):
    p = sub.add_parser("banner", help="Print the warble bird")
    p.set_defaults(func=cmd_banner, command_path="banner")


def cmd_banner(args):
    if args.json:
        return {"banner": banner.art()}
    # Human mode prints the art itself; the emitter has nothing to add.
    print(banner.art(color=banner.use_color(sys.stdout)))
    return None
