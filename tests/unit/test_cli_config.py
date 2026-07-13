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

import os
import shutil
import tempfile

from tests.unit import base
from chirp.cli import app
from chirp.cli.output import CliError, EXIT_VALIDATION, EXIT_NOTFOUND

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')


class TestCliConfig(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.parser = app.build_parser()
        self.tempdir = tempfile.mkdtemp()
        self.img = os.path.join(self.tempdir, 'cfg.img')
        shutil.copy(IMG, self.img)

    def _run(self, *argv):
        args = self.parser.parse_args(["--json", "config", *argv])
        return args.func(args)

    def test_list_returns_typed_settings(self):
        data = self._run("list", self.img)
        self.assertGreater(data["count"], 10)
        paths = {s["path"] for s in data["settings"]}
        self.assertIn("basic.beep", paths)
        beep = next(s for s in data["settings"] if s["path"] == "basic.beep")
        self.assertEqual(beep["type"], "boolean")

    def test_list_group_filter(self):
        data = self._run("list", self.img, "--group", "basic.")
        self.assertTrue(data["settings"])
        self.assertTrue(all(s["path"].startswith("basic.")
                            for s in data["settings"]))

    def test_get_by_path_and_bare_name(self):
        by_path = self._run("get", self.img, "--name", "basic.beep")
        by_name = self._run("get", self.img, "--name", "beep")
        self.assertEqual(by_path["setting"]["path"], "basic.beep")
        self.assertEqual(by_name["setting"]["path"], "basic.beep")

    def test_get_unknown_is_not_found(self):
        with self.assertRaises(CliError) as cm:
            self._run("get", self.img, "--name", "does_not_exist")
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_set_dry_run_does_not_persist(self):
        start = self._run("get", self.img, "--name",
                          "basic.beep")["setting"]["value"]
        d = self._run("set", self.img, "--name", "basic.beep",
                      "--value", str(not start))
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["old"], start)
        self.assertEqual(d["new"], (not start))
        # Nothing written: value on disk is unchanged.
        after = self._run("get", self.img, "--name",
                          "basic.beep")["setting"]["value"]
        self.assertEqual(after, start)

    def test_set_confirm_persists(self):
        start = self._run("get", self.img, "--name",
                          "basic.beep")["setting"]["value"]
        d = self._run("set", self.img, "--name", "basic.beep",
                      "--value", str(not start), "--confirm")
        self.assertTrue(d["written"])
        reloaded = self._run("get", self.img, "--name",
                             "basic.beep")["setting"]["value"]
        self.assertEqual(reloaded, (not start))

    def test_set_bad_boolean_is_validation(self):
        with self.assertRaises(CliError) as cm:
            self._run("set", self.img, "--name", "basic.beep",
                      "--value", "maybe")
        self.assertEqual(cm.exception.exit_code, EXIT_VALIDATION)

    def test_set_invalid_list_option_is_validation(self):
        # basic.save is a list setting; a bad option must be rejected.
        with self.assertRaises(CliError) as cm:
            self._run("set", self.img, "--name", "basic.save",
                      "--value", "not-an-option")
        self.assertEqual(cm.exception.exit_code, EXIT_VALIDATION)
