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
from unittest import mock

from tests.unit import base
from chirp.cli import app
from chirp.cli.output import CliError, EXIT_USAGE, EXIT_NOTFOUND
from chirp.drivers import generic_csv
from chirp.sources import repeaterbook

FIXTURE = os.path.join(os.path.dirname(__file__),
                       'rb-united_states-oregon.json')


class TestCliQuery(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()

    def _run(self, extra):
        out = os.path.join(self.tempdir, 'out.csv')
        argv = ['--json', 'query', 'repeaterbook',
                '--country', 'United States', '--state', 'Oregon',
                '-o', out] + extra
        args = self.parser.parse_args(argv)
        with mock.patch.object(repeaterbook.RepeaterBook, 'get_data',
                               return_value=FIXTURE):
            data = args.func(args)
        return out, data

    def test_fetch_writes_roundtrippable_csv(self):
        out, data = self._run(['--lat', '45', '--lon', '-122',
                               '--dist', '100'])
        self.assertGreater(data['count'], 20)
        self.assertEqual(data['output'], out)

        # The saved CSV must reload with the same non-empty count -- proving
        # every written row matched the 21-column contract.
        radio = generic_csv.CSVRadio(out)
        lo, hi = radio.get_features().memory_bounds
        nonempty = sum(0 if radio.get_memory(i).empty else 1
                       for i in range(lo, hi + 1))
        self.assertEqual(nonempty, data['count'])

    def test_dv_memories_are_skipped_not_corrupted(self):
        # The Oregon fixture contains D-STAR (DV) repeaters, which CHIRP's
        # generic-CSV serializer cannot round-trip; they must be reported as
        # skipped rather than silently corrupting the file.
        _, data = self._run(['--lat', '45', '--lon', '-122', '--dist', '100'])
        self.assertGreater(data['skipped'], 0)
        self.assertEqual(len(data['skipped_channels']), data['skipped'])

    def test_bad_latitude_is_usage_error(self):
        with self.assertRaises(CliError) as cm:
            self._run(['--lat', '200', '--lon', '0', '--dist', '10'])
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)

    def test_unknown_state_is_not_found(self):
        args = self.parser.parse_args(
            ['--json', 'query', 'repeaterbook',
             '--country', 'United States', '--state', 'Atlantis',
             '-o', os.path.join(self.tempdir, 'x.csv')])
        with self.assertRaises(CliError) as cm:
            args.func(args)
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)


class TestCachedDerivation(base.BaseTest):
    def test_zero_coordinates_count_as_supplied(self):
        from chirp.services import query as svc
        with mock.patch.object(svc, 'build_repeaterbook_params') as bp, \
             mock.patch.object(svc, 'validate_geo'), \
             mock.patch.object(svc, 'validate_place'):
            bp.side_effect = RuntimeError("stop")
            with self.assertRaises(RuntimeError):
                svc.repeaterbook_to_csv(
                    country="United States", state="X", output="x.csv",
                    lat=0.0, lon=0.0, dist=0.0)
            self.assertIs(bp.call_args.kwargs["cached"], True)
