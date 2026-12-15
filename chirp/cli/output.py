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

"""Machine contract for warble: JSON envelope, exit codes, CliError.

Everything the companion Claude skill relies on lives here. Commands build
plain ``data`` dicts and return them (or raise :class:`CliError`); this module
owns rendering and exit codes so command handlers stay unit-testable without
capturing stdout.
"""

import json
import sys

# Stable exit codes -- the skill branches on these.
EXIT_OK = 0
EXIT_USAGE = 2          # bad args (argparse also uses 2)
EXIT_VALIDATION = 3     # a channel failed the safety gate
EXIT_HARDWARE = 4       # serial / radio I/O error
EXIT_NETWORK = 5        # query / source failure
EXIT_NOTFOUND = 6       # unknown radio model, missing file, unknown stock


# Map a service-layer error ``code`` onto a process exit code. Anything not
# listed falls back to exit 1 (generic error).
_CODE_TO_EXIT = {
    "usage": EXIT_USAGE,
    "validation": EXIT_VALIDATION,
    "hardware": EXIT_HARDWARE,
    "network": EXIT_NETWORK,
    "not_found": EXIT_NOTFOUND,
}


class CliError(Exception):
    """Raised anywhere in a command; caught by app.main and rendered.

    :param message: human-readable message
    :param code: stable error code string (usage, validation, hardware,
        network, not_found, internal, error)
    :param exit_code: process exit code (see EXIT_* constants); derived
        from ``code`` when not given
    :param details: optional list of detail items (dicts or strings)
    """

    def __init__(self, message, code="error", exit_code=None, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.exit_code = (_CODE_TO_EXIT.get(code, 1) if exit_code is None
                          else exit_code)
        self.details = details or []


def cli_error(service_error):
    """Translate a :class:`chirp.services.errors.ServiceError` into a CliError.

    Keeps the machine contract (stable ``code`` + exit code) in one place so
    command handlers can just ``raise output.cli_error(e)`` when a service call
    fails.
    """
    return CliError(service_error.message,
                    code=service_error.code,
                    details=service_error.details)


class Emitter:
    """Render command results as a JSON envelope or human-readable text."""

    def __init__(self, command, as_json):
        self.command = command
        self.as_json = as_json

    def ok(self, data=None):
        if self.as_json:
            print(json.dumps({"status": "ok",
                              "command": self.command,
                              "data": data or {}},
                             default=str))
        else:
            if data is not None:
                print(_human_default(data))
            # JSON carries the warning inside data; a person at the
            # terminal needs it where they will see it.
            warning = data.get("warning") if isinstance(data, dict) else None
            if warning:
                print("warning: %s" % warning, file=sys.stderr)
        return EXIT_OK

    def fail(self, err):
        if self.as_json:
            print(json.dumps({"status": "error",
                              "command": self.command,
                              "error": {"code": err.code,
                                        "message": err.message,
                                        "details": err.details}}))
        else:
            print("error: %s" % err.message, file=sys.stderr)
            for d in err.details:
                print("  - %s" % _detail_line(d), file=sys.stderr)
        return err.exit_code


def _detail_line(detail):
    """Render one error detail for human output."""
    if isinstance(detail, dict):
        num = detail.get("number")
        reason = detail.get("reason") or detail.get("message") or ""
        if num is not None:
            return "#%s: %s" % (num, reason)
        return reason or json.dumps(detail)
    return str(detail)


def _human_default(data):
    """Best-effort human rendering of a command's result data."""
    return json.dumps(data, indent=2, sort_keys=True)
