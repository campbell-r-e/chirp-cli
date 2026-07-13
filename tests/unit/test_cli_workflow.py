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

"""End-to-end offline exercise of the skill's program-for-an-area workflow.

Runs query -> merge -> validate -> program(dry-run) against fixtures, with no
network and no hardware, confirming the JSON contract and exit codes the skill
relies on.
"""

import os
import shutil
import tempfile
from unittest import mock

from tests.unit import base
from chirp.cli import app
from chirp.cli.commands import program as program_cmd
from chirp.cli.output import CliError, EXIT_VALIDATION
from chirp.sources import repeaterbook

FIXTURE = os.path.join(os.path.dirname(__file__),
                       'rb-united_states-oregon.json')
IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class TestCliWorkflow(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)

    def _run(self, *argv, dst=None):
        args = self.parser.parse_args(["--json", *argv])
        if dst is not None:
            with mock.patch.object(program_cmd.radio_io, 'radio_from_image',
                                   return_value=dst):
                return args.func(args)
        return args.func(args)

    def _tmp(self, name):
        return os.path.join(self.tempdir, name)

    def test_area_program_flow_offline(self):
        repeaters = self._tmp('repeaters.csv')
        proposed = self._tmp('proposed.csv')

        # 1. query repeaterbook (mocked DB) filtered to UV-5R's bands.
        with mock.patch.object(repeaterbook.RepeaterBook, 'get_data',
                               return_value=FIXTURE):
            q = self._run('query', 'repeaterbook',
                          '--state', 'Oregon', '--lat', '45.52',
                          '--lon', '-122.68', '--dist', '60',
                          '--bands', '2m,70cm', '--modes', 'FM',
                          '-o', repeaters)
        self.assertGreater(q['count'], 0)

        # 2. merge in a stock preset, deduped. Stock adds channels; --dedup
        # may collapse a few that coincide with repeaters, so the merged
        # total sits between "repeaters only" and "repeaters + all stock".
        m = self._run('channels', 'merge', repeaters,
                      '--stock', 'US NOAA Weather Alert', '--dedup',
                      '-o', proposed)
        self.assertGreater(m['count'], q['count'])
        self.assertLessEqual(m['count'], q['count'] + self._stock_count())

        # 3. validate against the exact model -> must be clean (exit 0).
        v = self._run('channels', 'validate', proposed, '--for', MODEL)
        self.assertEqual(v['errors'], 0)

        # 4. program dry-run against the image -> previews, writes nothing.
        dst = self._recording_dst()
        d = self._run('program', self.img, proposed, dst=dst)
        self.assertTrue(d['dry_run'])
        self.assertEqual(d['would_write'], v['total'])
        self.assertNotIn('set_memory', self.calls)

    def test_out_of_band_channel_blocks_the_flow(self):
        # A proposed list with an out-of-band channel must fail validation
        # (exit 3) -- the skill's gate before any write.
        csv = self._tmp('bad.csv')
        self._run('channels', 'set', csv, '--number', '0', '--freq', '146.52')
        self._run('channels', 'set', csv, '--number', '1', '--freq', '902.5')
        with self.assertRaises(CliError) as cm:
            self._run('channels', 'validate', csv, '--for', MODEL)
        self.assertEqual(cm.exception.exit_code, EXIT_VALIDATION)

    def _stock_count(self):
        data = self._run('channels', 'list-stock')
        self.assertIn('US NOAA Weather Alert', data['stock'])
        out = self._tmp('noaa.csv')
        return self._run('channels', 'import-stock',
                         '--name', 'US NOAA Weather Alert', '-o', out)['count']

    def _recording_dst(self):
        from chirp import directory
        dst = directory.get_radio_by_image(self.img)
        self.calls = []
        dst.set_memory = lambda *a, **k: self.calls.append('set_memory')
        dst.save_mmap = lambda *a, **k: self.calls.append('save_mmap')
        return dst
