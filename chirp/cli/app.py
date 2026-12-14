#!/usr/bin/env python
#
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

"""warble -- a JSON-first CLI for radio programming.

Entry point + argparse subcommand dispatch. Command handlers just return a
``data`` dict or raise :class:`~chirp.cli.output.CliError`; ``main`` owns
rendering and exit codes so the machine contract in
:mod:`chirp.cli.output` stays stable.
"""

import argparse
import importlib.metadata
import json
import logging
import os
import sys

# The driver engine's logger (chirp/logger.py) redirects sys.stdout and
# sys.stderr to a debug.log file whenever stdin is not a TTY -- which is how a
# machine-facing CLI gets invoked (its stdout captured by a caller). That
# would silently swallow our JSON envelope. CHIRP_TESTENV is the engine's own
# escape hatch for that redirect; set it before importing anything from chirp
# so our console output always reaches the real streams.
os.environ.setdefault("CHIRP_TESTENV", "1")

# Stub the gettext translation global before importing drivers.
sys.modules['builtins']._ = lambda x: x  # type: ignore[attr-defined]

from chirp import logger, directory              # noqa: E402
from chirp.cli import output                      # noqa: E402
from chirp.services import errors as services_errors  # noqa: E402
from chirp.cli.commands import (                  # noqa: E402
    radios, download, upload, query, channels, program, bootscreen, config)

directory.import_drivers()

LOG = logging.getLogger("warble")


def _version_string():
    try:
        version = importlib.metadata.version("warble")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown"
    return "warble %s (Python %s)" % (version, sys.version.split()[0])


def build_parser():
    p = argparse.ArgumentParser(
        prog="warble",
        description="JSON-first CLI for radio programming")
    p.add_argument("--version", action="version", version=_version_string(),
                   help="Print version and exit")
    p.add_argument("--json", action="store_true",
                   help="Emit a single JSON object on stdout")
    logger.add_arguments(p)
    sub = p.add_subparsers(dest="command", required=True)
    for module in (radios, download, upload, query, channels, program,
                   bootscreen, config):
        module.register(sub)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    logger.handle_options(args)
    command = getattr(args, "command_path", args.command)
    emit = output.Emitter(command, args.json)
    try:
        data = args.func(args)
    except output.CliError as e:
        return emit.fail(e)
    except services_errors.ServiceError as e:
        # Safety net: any service error a handler didn't explicitly wrap still
        # renders on the stable exit-code contract instead of falling through
        # to the generic "internal" catch-all below.
        return emit.fail(output.cli_error(e))
    except KeyboardInterrupt:
        return emit.fail(output.CliError(
            "interrupted", code="interrupted", exit_code=1))
    except Exception as e:
        # Never leak a traceback to the skill; log it and emit a clean error.
        LOG.exception("unhandled error in %s", command)
        return emit.fail(output.CliError(
            str(e), code="internal", exit_code=1))
    # The handler succeeded (and may have written to a radio or a file), so a
    # rendering failure must not be reported as a failed command.
    try:
        return emit.ok(data)
    except Exception as e:
        LOG.exception("output failed after %s succeeded", command)
        print("warning: %s succeeded but its output could not be rendered: "
              "%s" % (command, e), file=sys.stderr)
        if args.json:
            # Callers parse stdout; give them a valid envelope that says the
            # command succeeded and its result data was lost.
            try:
                print(json.dumps({"status": "ok", "command": command,
                                  "data": {}, "render_error": str(e)}))
            except OSError:
                pass        # stdout itself is gone (closed pipe)
        return output.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
