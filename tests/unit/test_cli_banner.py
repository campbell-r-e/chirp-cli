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

"""The ASCII bird: shown to people at a terminal, never to scripts."""

import contextlib
import io
import json
import os
import re
from unittest import mock

from tests.unit import base
from chirp.cli import app, banner
from chirp.cli.output import EXIT_OK, EXIT_USAGE

ANSI = re.compile(r"\033\[[0-9;]*m")


class _Tty(io.StringIO):
    def isatty(self):
        return True


def run(argv, stream=None):
    """Run warble's main and return (exit code, stdout text)."""
    stream = stream or io.StringIO()
    with contextlib.redirect_stdout(stream):
        try:
            code = app.main(argv)
        except SystemExit as e:
            code = e.code
    return code, stream.getvalue()


class TestBannerArt(base.BaseTest):
    def test_mask_matches_the_art(self):
        for line, mask in zip(banner._ART, banner._MASK, strict=True):
            line = line.rstrip()
            self.assertLessEqual(len(mask.rstrip()), len(line), line)
            for ch, key in zip(line, mask.ljust(len(line))):
                self.assertEqual(ch == " ", key == " ", line)
                if key != " ":
                    self.assertIn(key, banner._COLORS)

    def test_plain_art_has_no_escapes_and_fits_narrow_terminals(self):
        text = banner.art()
        self.assertNotIn("\033", text)
        self.assertLessEqual(max(len(x) for x in text.splitlines()), 40)

    def test_color_art_is_the_plain_art_plus_colors(self):
        colored = banner.art(color=True)
        self.assertIn("\033[38;5;214m", colored)
        self.assertEqual(ANSI.sub("", colored), banner.art())
        for line in colored.splitlines():
            if "\033" in line:
                self.assertTrue(line.endswith(banner._RESET), line)

    def test_color_only_on_a_terminal_that_allows_it(self):
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            os.environ.pop("NO_COLOR", None)
            self.assertTrue(banner.use_color(_Tty()))
            self.assertFalse(banner.use_color(io.StringIO()))
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertFalse(banner.use_color(_Tty()))
        with mock.patch.dict(os.environ, {"TERM": "dumb"}):
            os.environ.pop("NO_COLOR", None)
            self.assertFalse(banner.use_color(_Tty()))


class TestBannerInTheCli(base.BaseTest):
    def test_banner_command_human(self):
        code, out = run(["banner"])
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(out, banner.art() + "\n")

    def test_banner_command_json(self):
        code, out = run(["--json", "banner"])
        self.assertEqual(code, EXIT_OK)
        env = json.loads(out)
        self.assertEqual(env["status"], "ok")
        self.assertEqual(env["data"]["banner"], banner.art())

    def test_version_to_a_script_has_no_banner(self):
        code, out = run(["--version"])
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("warble "), out)

    def test_version_on_a_terminal_shows_the_bird(self):
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            code, out = run(["--version"], _Tty())
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(banner.art()), out)
        self.assertIn("\nwarble ", out)

    def test_json_version_on_a_terminal_has_no_banner(self):
        code, out = run(["--json", "--version"], _Tty())
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("warble "), out)

    def test_no_command_shows_help_and_usage_exit(self):
        code, out = run([])
        self.assertEqual(code, EXIT_USAGE)
        self.assertTrue(out.startswith("usage: warble"), out)

    def test_no_command_on_a_terminal_shows_the_bird_first(self):
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            code, out = run([], _Tty())
        self.assertEqual(code, EXIT_USAGE)
        self.assertTrue(out.startswith(banner.art()), out)
        self.assertIn("usage: warble", out)
