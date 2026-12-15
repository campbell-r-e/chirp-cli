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

"""``warble program`` -- the safe channel write path.

A thin command over :mod:`chirp.services.program`, which owns the safety
pipeline (validation gate, diff, backup, write). This module only parses
arguments and maps service errors onto the CLI's code/exit-code contract.
"""

from chirp.cli import radio_io    # noqa: F401  (patched by tests)
from chirp.cli import output
from chirp.services import errors as service_errors
from chirp.services import program as program_service


def register(sub):
    p = sub.add_parser("program", help="Safely program channels to a radio")
    p.add_argument("current",
                   help="Current radio image (.img) for offline dry-run/write")
    p.add_argument("proposed", help="Proposed channel list (CSV)")
    p.add_argument("--radio", help="Radio model (required with --port)")
    p.add_argument("--port", help="Serial port (hardware write)")
    p.add_argument("--dry-run", action="store_true",
                   help="Preview only; never write (default behavior)")
    p.add_argument("--confirm", action="store_true",
                   help="Required to actually write")
    p.add_argument("--no-backup", action="store_true",
                   help="Skip the pre-write backup (a copy of the current "
                        "image, not a fresh read of the radio). Writing to "
                        "hardware with --no-backup also needs "
                        "--i-understand-no-restore")
    p.add_argument("--i-understand-no-restore", action="store_true",
                   dest="no_restore_ack",
                   help="Acknowledge that a hardware write with --no-backup "
                        "leaves no restore point")
    p.add_argument("--no-verify", action="store_true",
                   help="Skip the read-back after a hardware write. By "
                        "default the radio is read back in a new session "
                        "and compared with what was written; a difference "
                        "exits 4, and an unreadable radio exits 0 with "
                        "verify.status=unreadable and a warning (power-cycle "
                        "the radio and run `download` to confirm)")
    p.add_argument("--backup",
                   help="Explicit backup file path. The backup is a copy of "
                        "the input image, not a fresh read of the radio; an "
                        "existing file is never overwritten")
    p.add_argument("--when",
                   help="Timestamp for the default backup filename "
                        "(default: current UTC time)")
    p.set_defaults(func=cmd_program, command_path="program")


def cmd_program(args):
    try:
        return program_service.program_channels(
            args.current, args.proposed, radio=args.radio, port=args.port,
            confirm=args.confirm, dry_run=args.dry_run,
            backup=not args.no_backup, backup_path=args.backup,
            when=args.when, acknowledge_no_restore=args.no_restore_ack,
            verify=not args.no_verify)
    except service_errors.ServiceError as e:
        raise output.cli_error(e)
