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
from chirp.drivers import generic_csv
from chirp.services import errors
from chirp.services import query as query_svc
from chirp.sources import repeaterbook

FIXTURE = os.path.join(os.path.dirname(__file__),
                       'rb-united_states-oregon.json')


class TestBuildRepeaterbookParams(base.BaseTest):
    """The do_fetch param schema is the contract the CLI and GUI both build."""

    def test_shape_matches_do_fetch_contract(self):
        params = query_svc.build_repeaterbook_params(
            country='United States', state='Oregon',
            lat='45', lon='-122', dist='100', filter='County',
            bands=[(144000000, 148000000)], modes=['FM'],
            service='', service_display='Amateur',
            fmconv=False, openonly=True, cached=False)
        self.assertEqual(params, {
            'country': 'United States', 'state': 'Oregon',
            'lat': '45', 'lon': '-122', 'dist': '100', 'filter': 'County',
            'bands': [(144000000, 148000000)], 'modes': ['FM'],
            'service': '', 'service_display': 'Amateur',
            'fmconv': False, 'openonly': True, 'cached': False})

    def test_service_display_defaults_from_service(self):
        amateur = query_svc.build_repeaterbook_params(
            country='United States', state='Oregon', lat=None, lon=None,
            dist=None, filter='', bands=[], modes=[], service='',
            fmconv=False, openonly=False, cached=False)
        self.assertEqual(amateur['service_display'], 'Amateur')
        gmrs = query_svc.build_repeaterbook_params(
            country='United States', state='Oregon', lat=None, lon=None,
            dist=None, filter='', bands=[], modes=[], service='gmrs',
            fmconv=False, openonly=False, cached=False)
        self.assertEqual(gmrs['service_display'], 'Gmrs')


class TestValidation(base.BaseTest):
    def test_bad_latitude_is_usage_error(self):
        with self.assertRaises(errors.UsageError):
            query_svc.validate_geo(lat=200, lon=0, dist=10)

    def test_bad_distance_is_usage_error(self):
        with self.assertRaises(errors.UsageError):
            query_svc.validate_geo(dist=99999)

    def test_unknown_country_is_not_found(self):
        with self.assertRaises(errors.NotFoundError):
            query_svc.validate_place('Atlantis', 'Oregon')

    def test_unknown_state_is_not_found(self):
        with self.assertRaises(errors.NotFoundError):
            query_svc.validate_place('United States', 'Atlantis')


class TestRepeaterbookToCsv(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()

    def _run(self, **kw):
        out = os.path.join(self.tempdir, 'out.csv')
        with mock.patch.object(repeaterbook.RepeaterBook, 'get_data',
                               return_value=FIXTURE):
            data = query_svc.repeaterbook_to_csv(
                country='United States', state='Oregon', output=out,
                lat=45, lon=-122, dist=100, **kw)
        return out, data

    def test_writes_roundtrippable_csv(self):
        out, data = self._run()
        self.assertGreater(data['count'], 20)
        self.assertEqual(data['output'], out)
        # Every written row must reload -- proving the 21-column contract held.
        radio = generic_csv.CSVRadio(out)
        lo, hi = radio.get_features().memory_bounds
        nonempty = sum(0 if radio.get_memory(i).empty else 1
                       for i in range(lo, hi + 1))
        self.assertEqual(nonempty, data['count'])

    def test_dv_memories_are_skipped_not_corrupted(self):
        _, data = self._run()
        self.assertGreater(data['skipped'], 0)
        self.assertEqual(len(data['skipped_channels']), data['skipped'])

    def test_network_failure_wrapped(self):
        out = os.path.join(self.tempdir, 'x.csv')
        with mock.patch.object(repeaterbook.RepeaterBook, 'do_fetch',
                               side_effect=RuntimeError('boom')):
            with self.assertRaises(errors.NetworkError):
                query_svc.repeaterbook_to_csv(
                    country='United States', state='Oregon', output=out)
