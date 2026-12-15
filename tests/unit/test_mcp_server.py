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

"""Schema and registration guards for the MCP server."""

import asyncio
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

try:
    import mcp  # noqa: F401
except ImportError:
    raise unittest.SkipTest("the mcp extra is not installed")

from chirp.mcp_server import server  # noqa: E402

READ_ONLY = {
    "radios_list", "radios_detect", "download", "query_repeaterbook",
    "query_indianahamradio",
    "channels_list", "channels_merge", "channels_validate",
    "channels_list_stock", "channels_import_stock", "config_list",
    "config_get", "bootscreen_info", "program_dry_run",
    "upload_image_preview", "bootscreen_preview"}
WRITES = {"program_write", "upload_image", "bootscreen_upload",
          "config_set"}
PLAN_ONLY = {"program_write", "upload_image", "bootscreen_upload"}
FORBIDDEN = ("args", "argv", "flag", "command", "cmd", "extra", "options",
             "backup", "confirm", "restore", "force", "overwrite")
ALLOWED_BACKUP_PARAMS = {"backup_dir", "backup_image"}   # paths, never on/off


def _tools():
    srv = server.build_server()
    listed = asyncio.run(srv.list_tools())
    tools = getattr(listed, "tools", listed)
    return srv, {t.name: t for t in tools}


def _ann(t):
    return t.annotations


class TestServerSurface(unittest.TestCase):
    def test_exact_tool_set(self):
        _srv, tools = _tools()
        self.assertEqual(set(tools), READ_ONLY | WRITES)

    def test_no_generic_runner(self):
        _srv, tools = _tools()
        for name in tools:
            for bad in ("exec", "shell", "warble", "cli", "invoke"):
                self.assertNotIn(bad, name)
            self.assertNotIn("run_", name)

    def test_no_arbitrary_flags_or_argv_in_any_schema(self):
        _srv, tools = _tools()
        for name, t in tools.items():
            schema = t.input_schema
            for param, spec in schema.get("properties", {}).items():
                self.assertFalse(
                    any(f in param.lower() for f in FORBIDDEN)
                    and param not in ALLOWED_BACKUP_PARAMS,
                    "%s.%s looks like a flag/argv/backup switch" % (
                        name, param))
                # a list parameter may only hold file names/models
                if spec.get("type") == "array":
                    self.assertEqual(spec["items"], {"type": "string"})
            self.assertNotEqual(schema.get("additionalProperties"), True)
            # no free-form object parameters either
            for spec in schema.get("properties", {}).values():
                self.assertNotEqual(spec.get("type"), "object")

    def test_no_backup_switch_anywhere(self):
        _srv, tools = _tools()
        for name, t in tools.items():
            for param, spec in t.input_schema.get("properties", {}).items():
                if "backup" in param.lower():
                    self.assertIn(param, ALLOWED_BACKUP_PARAMS)
                    self.assertIn("string", json.dumps(spec))
                    self.assertNotIn("boolean", json.dumps(spec))

    def test_plan_write_tools_take_only_plan_id(self):
        _srv, tools = _tools()
        for name in PLAN_ONLY:
            props = tools[name].input_schema["properties"]
            self.assertEqual(list(props), ["plan_id"], name)
            self.assertEqual(tools[name].input_schema["required"],
                             ["plan_id"])

    def test_annotations(self):
        _srv, tools = _tools()
        for name in WRITES:
            a = _ann(tools[name])
            self.assertTrue(a.destructive_hint, name)
            self.assertFalse(a.read_only_hint, name)
            self.assertTrue(tools[name].description.startswith(
                "DESTRUCTIVE"), name)
        for name in READ_ONLY:
            a = _ann(tools[name])
            self.assertFalse(a.destructive_hint, name)
        for name in ("radios_list", "channels_list", "channels_validate",
                     "config_get", "config_list", "bootscreen_info",
                     "program_dry_run"):
            self.assertTrue(_ann(tools[name]).read_only_hint, name)

    def test_extra_arguments_do_not_reach_the_tool(self):
        srv, _tools_ = _tools()
        result = asyncio.run(srv.call_tool(
            "radios_list", {"vendor": "Baofeng_UV", "--no-backup": True}))
        text = str(result)
        self.assertNotIn("no-backup", text.replace(
            "'--no-backup': True", ""))

    def test_errors_set_is_error_and_keep_the_json_body(self):
        srv, _t = _tools()
        bad = asyncio.run(srv.call_tool(
            "program_write", {"plan_id": "does-not-exist"}))
        self.assertTrue(bad.is_error)
        body = json.loads(bad.content[0].text)
        self.assertEqual(body["status"], "error")
        self.assertEqual(body["command"], "program.write")
        self.assertEqual(body["error"]["code"], "usage")
        good = asyncio.run(srv.call_tool("radios_list", {"vendor": "zzzz"}))
        self.assertFalse(good.is_error)
        self.assertEqual(json.loads(good.content[0].text)["status"], "ok")

    def test_restore_previews_require_a_backup_image(self):
        _srv, tools = _tools()
        for name in ("upload_image_preview", "bootscreen_preview"):
            schema = tools[name].input_schema
            self.assertIn("backup_image", schema["required"], name)
            self.assertIn("download", tools[name].description, name)

    def test_stdio_server_starts_and_lists_tools(self):
        """Real stdio handshake in a subprocess; no tool is called."""
        code = (
            "import asyncio\n"
            "from mcp import ClientSession, StdioServerParameters\n"
            "from mcp.client.stdio import stdio_client\n"
            "async def main():\n"
            "    p = StdioServerParameters(command=%r, args=['-m', "
            "'chirp.mcp_server.server'])\n"
            "    async with stdio_client(p) as (r, w):\n"
            "        async with ClientSession(r, w) as s:\n"
            "            await s.initialize()\n"
            "            t = await s.list_tools()\n"
            "            print(len(t.tools))\n"
            "asyncio.run(main())\n" % sys.executable)
        out = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True,
            timeout=60, cwd=os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))))
        self.assertEqual(out.stdout.strip(), str(len(READ_ONLY | WRITES)),
                         out.stderr)


class TestLauncher(unittest.TestCase):
    def test_without_the_extra_prints_install_hint_and_exits_1(self):
        from chirp.mcp_server import launcher
        import io
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"mcp": None}):
            for name in list(sys.modules):
                if name == "chirp.mcp_server.server" or \
                        name.startswith("mcp."):
                    del sys.modules[name]
            with mock.patch.object(sys, "stderr", err):
                self.assertEqual(launcher.main(), 1)
        self.assertIn("warble[mcp]", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
