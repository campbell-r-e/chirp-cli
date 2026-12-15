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

"""``warble-mcp``: a stdio MCP server exposing warble as fixed, typed tools.

Safety shape (the approved design):

- Read-only tools are separate from write tools, so a client can set the
  former to "always allow" and keep asking for the latter.
- Write tools (``program_write``, ``upload_image``, ``bootscreen_upload``)
  take ONLY a ``plan_id`` from a fresh preview of the same inputs.
  ``config_set`` edits an image file, never a radio.
- There is no tool that runs warble with arguments, and no parameter that
  disables backups.

Not yet live-tested against a real radio.
"""

from typing import Literal

import functools
import json

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from chirp.mcp_server.tools import Tools

INSTRUCTIONS = (
    "Tools for backing up and programming amateur/GMRS radios. Writing to a "
    "radio needs a preview first: call program_dry_run (or "
    "upload_image_preview / bootscreen_preview), show the user the result, "
    "then call the matching write tool with only the plan_id. Raw restores "
    "and boot-screen uploads need a fresh `download` of the radio as their "
    "backup first. Backups never overwrite an existing file.")

_READ = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                        idempotent_hint=True, open_world_hint=False)
_READ_NET = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            open_world_hint=True)
# Reads the radio (or the network) and creates a NEW local file; never
# replaces one.
_NEW_FILE = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                            idempotent_hint=False, open_world_hint=False)
_NEW_FILE_NET = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                                idempotent_hint=False, open_world_hint=True)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True,
                         idempotent_hint=False, open_world_hint=False)

_DESTRUCTIVE = "DESTRUCTIVE: "


def _as_result(envelope):
    """Success: the envelope dict. Failure: the same JSON with isError set."""
    if envelope.get("status") == "ok":
        return envelope
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(envelope))],
        is_error=True)


def build_server(tools=None):
    """Create the server with every tool registered (``tools`` for tests)."""
    t = tools or Tools()
    mcp = MCPServer("warble", instructions=INSTRUCTIONS)

    def tool(annotations, description):
        def deco(func):
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                return _as_result(func(*args, **kwargs))
            return mcp.tool(annotations=annotations,
                            description=description)(wrapper)
        return deco

    # ---- read-only -------------------------------------------------

    @tool(_READ, "List supported radio models, optionally by name prefix.")
    def radios_list(vendor: str | None = None) -> dict:
        return t.radios_list(vendor)

    @tool(_READ, "Ask a connected radio family to identify its exact "
                 "variant (reads the serial port; writes nothing).")
    def radios_detect(radio: str, port: str) -> dict:
        return t.radios_detect(radio, port)

    @tool(_NEW_FILE, "Back up a connected radio to a NEW .img file at "
                     "output_path (reads the radio; refuses to overwrite an "
                     "existing file). Returns the path.")
    def download(radio: str, port: str, output_path: str) -> dict:
        return t.download(radio, port, output_path)

    @tool(_NEW_FILE_NET, "Query RepeaterBook and save a NEW channel CSV at "
                         "output_path (refuses to overwrite).")
    def query_repeaterbook(
            state: str, output_path: str, country: str = "United States",
            lat: float | None = None, lon: float | None = None,
            dist: int | None = None, bands: str | None = None,
            modes: str | None = None,
            service: Literal["amateur", "gmrs"] = "amateur",
            text_filter: str | None = None, open_only: bool = False,
            fm_convert: bool = False) -> dict:
        return t.query_repeaterbook(
            state, output_path, country, lat, lon, dist, bands, modes,
            service, text_filter, open_only, fm_convert)

    @tool(_NEW_FILE_NET, "Query indianahamradio.com (Indiana repeaters) and "
                         "save a NEW channel CSV at output_path (refuses to "
                         "overwrite). clubs_only keeps only machines a "
                         "club's own page confirms.")
    def query_indianahamradio(
            output_path: str, county: str | None = None,
            bands: str | None = None, modes: str | None = None,
            clubs_only: bool = False) -> dict:
        return t.query_indianahamradio(
            output_path, county, bands, modes, clubs_only)

    @tool(_READ, "List the channels in a CSV or .img file.")
    def channels_list(file: str) -> dict:
        return t.channels_list(file)

    @tool(_NEW_FILE, "Merge channel sources into a NEW CSV at output_path "
                     "(refuses to overwrite).")
    def channels_merge(base: str, output_path: str,
                       add: list[str] | None = None,
                       stock: list[str] | None = None,
                       dedup: bool = False) -> dict:
        return t.channels_merge(base, output_path, add, stock, dedup)

    @tool(_READ, "Check a channel CSV against a radio model offline.")
    def channels_validate(file: str, for_model: str) -> dict:
        return t.channels_validate(file, for_model)

    @tool(_READ, "List the built-in stock channel lists.")
    def channels_list_stock() -> dict:
        return t.channels_list_stock()

    @tool(_NEW_FILE, "Copy a stock channel list to a NEW CSV at "
                     "output_path (refuses to overwrite).")
    def channels_import_stock(name: str, output_path: str) -> dict:
        return t.channels_import_stock(name, output_path)

    @tool(_READ, "List the settings stored in a radio image file.")
    def config_list(file: str, group: str | None = None) -> dict:
        return t.config_list(file, group)

    @tool(_READ, "Read one setting from a radio image file.")
    def config_get(file: str, name: str) -> dict:
        return t.config_get(file, name)

    @tool(_READ, "Report whether a radio model supports boot-screen images.")
    def bootscreen_info(radio: str) -> dict:
        return t.bootscreen_info(radio)

    # ---- previews (no radio write; return a single-use plan_id) -----

    @tool(_READ, "Preview programming channels from a CSV into a radio "
                 "image. Validates and diffs; writes nothing. Returns a "
                 "plan_id (valid about 10 minutes, single use, bound to the "
                 "exact image and CSV contents) for program_write. "
                 "backup_dir is where the pre-write backup goes (must "
                 "exist and be writable; default: next to the image).")
    def program_dry_run(image: str, csv: str, radio: str | None = None,
                        port: str | None = None,
                        backup_dir: str | None = None) -> dict:
        return t.program_dry_run(image, csv, radio, port, backup_dir)

    @tool(_READ, "Preview restoring a raw .img to a radio (validates the "
                 "image; opens no port). REQUIRES backup_image: first run "
                 "this server's `download` tool (its own port session) and "
                 "pass the file it saved. Only files saved by `download` in "
                 "this session count, unchanged, under 30 minutes old, same "
                 "radio model, with different contents from the image being "
                 "uploaded. Returns a plan_id for upload_image.")
    def upload_image_preview(radio: str, port: str, image: str,
                             backup_image: str) -> dict:
        return t.upload_image_preview(radio, port, image, backup_image)

    @tool(_READ, "Preview a boot-screen upload (validates and scales the "
                 "picture; opens no port). REQUIRES backup_image: first run "
                 "this server's `download` tool (its own port session) and "
                 "pass the file it saved. Only files saved by `download` in "
                 "this session count, unchanged, under 30 minutes old, same "
                 "radio model. Returns a plan_id for bootscreen_upload.")
    def bootscreen_preview(radio: str, port: str, image: str,
                           backup_image: str) -> dict:
        return t.bootscreen_preview(radio, port, image, backup_image)

    # ---- writes (approve every time) --------------------------------

    @tool(_WRITE, _DESTRUCTIVE + (
        "WRITES TO THE RADIO (or edits the image "
        "file when the plan had no port). Takes only the plan_id "
        "from program_dry_run, after the user has seen the "
        "preview. A timestamped backup is always taken first and "
        "never overwrites a file. The backup is a copy of the "
        "input image, not a fresh read of the radio. The radio is then "
        "read back and compared; the result has a `verify` object. "
        "Report verify.status to the user; a mismatch is an error, and "
        "`unreadable` means the write is unconfirmed (power-cycle and "
        "`download`)."))
    def program_write(plan_id: str) -> dict:
        return t.program_write(plan_id)

    @tool(_WRITE, _DESTRUCTIVE + (
        "OVERWRITES THE RADIO with a raw image "
        "(restore). Takes only the plan_id from "
        "upload_image_preview, which required a recent download of the "
        "radio as the backup. The radio is read back and compared; the "
        "result has a `verify` object (a mismatch is an error, "
        "`unreadable` means unconfirmed). Echoes a one-line summary."))
    def upload_image(plan_id: str) -> dict:
        return t.upload_image(plan_id)

    @tool(_WRITE, _DESTRUCTIVE + (
        "WRITES A BOOT-SCREEN IMAGE TO THE RADIO. "
        "Takes only the plan_id from bootscreen_preview, which required a "
        "recent download of the radio as the backup."))
    def bootscreen_upload(plan_id: str) -> dict:
        return t.bootscreen_upload(plan_id)

    @tool(_WRITE, _DESTRUCTIVE + (
        "EDITS A SETTING IN AN IMAGE FILE (never "
        "touches a radio). A timestamped backup copy of the image "
        "is saved first; the result shows old and new values."))
    def config_set(file: str, name: str, value: str) -> dict:
        return t.config_set(file, name, value)

    return mcp


def main():
    build_server().run("stdio")


if __name__ == "__main__":
    main()
