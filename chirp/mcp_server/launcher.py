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

"""Console entry point for ``warble-mcp``.

Kept free of any ``mcp`` import so that running it without the optional
extra gives a clear message instead of a traceback.
"""

import importlib
import sys

MESSAGE = ("warble-mcp needs the optional MCP support, which is not "
           "installed. Install it with:\n"
           "  uv tool install 'warble[mcp] @ "
           "git+https://github.com/campbell-r-e/chirp-cli'\n"
           "or, in a virtual environment, pip install 'warble[mcp]'.")


def main():
    try:
        server = importlib.import_module("chirp.mcp_server.server")
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "mcp":
            raise
        print(MESSAGE, file=sys.stderr)
        return 1
    server.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
