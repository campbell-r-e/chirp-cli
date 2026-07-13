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
from unittest import mock

from tests.unit import base
from chirp import chirp_common, directory
from chirp.cli import app
from chirp.cli.commands import program
from chirp.cli.output import CliError, EXIT_VALIDATION

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class TestCliProgram(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)

    def _proposed(self, *freqs):
        from chirp.drivers import generic_csv
        radio = generic_csv.CSVRadio(None)
        radio.clear()
        for i, freq in enumerate(freqs):
            m = chirp_common.Memory()
            m.number = i
            m.empty = False
            m.freq = freq
            m.name = "T%d" % i
            radio.set_memory(m)
        path = os.path.join(self.tempdir, 'prop.csv')
        radio.save(path)
        return path

    def _recording_dst(self):
        """A real loaded UV-5R radio with write ops replaced by recorders."""
        dst = directory.get_radio_by_image(self.img)
        self.calls = []
        dst.set_memory = lambda *a, **k: self.calls.append('set_memory')
        dst.sync_out = lambda *a, **k: self.calls.append('sync_out')
        dst.sync_in = lambda *a, **k: self.calls.append('sync_in')
        dst.save_mmap = lambda *a, **k: self.calls.append('save_mmap')
        return dst

    def _run(self, argv, dst):
        args = self.parser.parse_args(["--json", "program", *argv])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst):
            return args.func(args)

    # ---- invariant 1: no --confirm => nothing is written ----------------
    def test_dry_run_never_writes(self):
        dst = self._recording_dst()
        data = self._run([self.img, self._proposed(146520000, 446000000)],
                         dst)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["would_write"], 2)
        self.assertNotIn('set_memory', self.calls)
        self.assertNotIn('sync_out', self.calls)
        self.assertNotIn('save_mmap', self.calls)

    # ---- invariant 2: incompatible channel => abort, nothing written ----
    def test_incompatible_aborts_before_write(self):
        dst = self._recording_dst()
        # 902 MHz is out of the UV-5R's supported ranges.
        proposed = self._proposed(146520000, 902500000)
        with self.assertRaises(CliError) as cm:
            self._run([self.img, proposed, "--confirm"], dst)
        self.assertEqual(cm.exception.exit_code, EXIT_VALIDATION)
        self.assertNotIn('set_memory', self.calls)
        self.assertNotIn('save_mmap', self.calls)
        detail_nums = [d["number"] for d in cm.exception.details]
        self.assertIn(1, detail_nums)

    # ---- invariant 3: confirm => backup happens before the first write --
    def test_confirm_backs_up_before_writing(self):
        dst = self._recording_dst()
        bkp = os.path.join(self.tempdir, 'backup.img')
        data = self._run(
            [self.img, self._proposed(146520000, 446000000),
             "--confirm", "--backup", bkp], dst)
        self.assertEqual(data["written"], 2)
        self.assertEqual(data["backup"], bkp)
        # The first save_mmap (the backup) must precede any set_memory.
        self.assertIn('save_mmap', self.calls)
        self.assertIn('set_memory', self.calls)
        self.assertLess(self.calls.index('save_mmap'),
                        self.calls.index('set_memory'))

    def test_no_backup_skips_backup(self):
        dst = self._recording_dst()
        data = self._run(
            [self.img, self._proposed(146520000),
             "--confirm", "--no-backup"], dst)
        self.assertIsNone(data["backup"])
        self.assertIn('set_memory', self.calls)
