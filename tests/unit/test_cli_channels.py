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
import tempfile

from tests.unit import base
from chirp.cli import app
from chirp.cli.output import CliError, EXIT_VALIDATION, EXIT_NOTFOUND

# Bands: 130-176, 220-260, 400-520 MHz -- rejects 902 MHz.
STRICT_MODEL = "Baofeng_UV-5R"
STOCK = "US NOAA Weather Alert"


class TestCliChannels(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()

    def _run(self, *argv):
        args = self.parser.parse_args(["--json", "channels", *argv])
        return args.func(args)

    def _tmp(self, name):
        return os.path.join(self.tempdir, name)

    def test_set_then_list_roundtrips(self):
        csv = self._tmp("a.csv")
        self._run("set", csv, "--number", "0",
                  "--freq", "146.520", "--name", "Simplex", "--mode", "FM")
        self._run("set", csv, "--number", "1",
                  "--freq", "146.940", "--name", "Rptr",
                  "--duplex", "-", "--offset", "0.600",
                  "--tmode", "Tone", "--rtone", "100.0")
        data = self._run("list", csv)
        self.assertEqual(data["count"], 2)
        by_num = {c["number"]: c for c in data["channels"]}
        self.assertEqual(by_num[0]["freq"], 146520000)
        self.assertEqual(by_num[0]["name"], "Simplex")
        self.assertEqual(by_num[1]["duplex"], "-")
        self.assertEqual(by_num[1]["offset"], 600000)
        self.assertEqual(by_num[1]["tmode"], "Tone")

    def test_erase_removes_channel(self):
        csv = self._tmp("e.csv")
        self._run("set", csv, "--number", "0", "--freq", "146.520")
        self._run("set", csv, "--number", "1", "--freq", "147.000")
        self._run("erase", csv, "--number", "1")
        self.assertEqual(self._run("list", csv)["count"], 1)

    def test_validate_in_band_ok(self):
        csv = self._tmp("ok.csv")
        self._run("set", csv, "--number", "0", "--freq", "146.520")
        self._run("set", csv, "--number", "1", "--freq", "446.000")
        data = self._run("validate", csv, "--for", STRICT_MODEL)
        self.assertEqual(data["errors"], 0)
        self.assertEqual(data["total"], 2)

    def test_validate_out_of_band_fails(self):
        csv = self._tmp("bad.csv")
        self._run("set", csv, "--number", "0", "--freq", "146.520")
        self._run("set", csv, "--number", "1", "--freq", "902.500")
        with self.assertRaises(CliError) as cm:
            self._run("validate", csv, "--for", STRICT_MODEL)
        err = cm.exception
        self.assertEqual(err.exit_code, EXIT_VALIDATION)
        # The details must name the offending channel.
        bad = [d for d in err.details if d.get("number") == 1]
        self.assertEqual(len(bad), 1)
        self.assertFalse(bad[0]["ok"])

    def test_import_stock_reloads(self):
        out = self._tmp("stock.csv")
        data = self._run("import-stock", "--name", STOCK, "-o", out)
        self.assertGreater(data["count"], 0)
        # The written file must reload with the same count.
        reload = self._run("list", out)
        self.assertEqual(reload["count"], data["count"])

    def test_unknown_stock_is_not_found(self):
        with self.assertRaises(CliError) as cm:
            self._run("import-stock", "--name", "No Such Stock",
                      "-o", self._tmp("x.csv"))
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_merge_renumbers_and_dedups(self):
        base_csv = self._tmp("base.csv")
        self._run("set", base_csv, "--number", "0", "--freq", "146.520")
        self._run("set", base_csv, "--number", "1", "--freq", "147.000")
        add_csv = self._tmp("add.csv")
        # 146.520 duplicates base #0; 148.000 is new.
        self._run("set", add_csv, "--number", "0", "--freq", "146.520")
        self._run("set", add_csv, "--number", "1", "--freq", "148.000")

        out = self._tmp("merged.csv")
        merged = self._run("merge", base_csv, "--add", add_csv,
                           "--dedup", "-o", out)
        self.assertEqual(merged["count"], 3)
        listing = self._run("list", out)
        self.assertEqual([c["number"] for c in listing["channels"]],
                         [0, 1, 2])
        freqs = {c["freq"] for c in listing["channels"]}
        self.assertEqual(freqs, {146520000, 147000000, 148000000})

    def test_list_stock_nonempty(self):
        data = self._run("list-stock")
        self.assertGreater(data["count"], 0)
        self.assertIn(STOCK, data["stock"])
