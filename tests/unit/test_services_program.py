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
from chirp import chirp_common
from chirp.cli import app
from chirp.drivers import generic_csv
from chirp.services import errors as service_errors
from chirp.services import program as svc

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class TestProgramService(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)

    def _csv(self, *freqs):
        radio = generic_csv.CSVRadio(None)
        radio.clear()
        for i, freq in enumerate(freqs):
            m = chirp_common.Memory()
            m.number = i
            m.empty = False
            m.freq = freq
            radio.set_memory(m)
        path = os.path.join(self.tempdir, 'prop.csv')
        radio.save(path)
        return path

    def test_validation_failure_is_a_service_error(self):
        with self.assertRaises(service_errors.ValidationError) as cm:
            svc.program_channels(self.img, self._csv(146520000, 902500000),
                                 confirm=True)
        self.assertEqual(cm.exception.code, "validation")
        self.assertEqual([d["number"] for d in cm.exception.details], [1])

    def test_validate_and_program_share_the_plan_builder(self):
        csv = self._csv(146520000)
        with mock.patch.object(svc, 'build_plan',
                               wraps=svc.build_plan) as bp:
            svc.validate_channels(MODEL, csv)
            svc.program_channels(self.img, csv)
        self.assertEqual(bp.call_count, 2)

    def test_validate_flags_what_program_rejects(self):
        csv = self._csv(146520000, 902500000)
        planned = svc.validate_channels(MODEL, csv)
        self.assertEqual([f["number"] for f in planned.failures], [1])

    def test_missing_image_is_not_found(self):
        with self.assertRaises(service_errors.NotFoundError):
            svc.program_channels(os.path.join(self.tempdir, 'no.img'),
                                 self._csv(146520000))

    def test_cli_error_translation_keeps_code_and_details(self):
        from chirp.cli.output import CliError
        err = svc.from_cli_error(CliError("x", code="usage",
                                          details=[{"a": 1}]))
        self.assertIsInstance(err, service_errors.UsageError)
        self.assertEqual(err.details, [{"a": 1}])

    def test_app_main_still_renders_service_errors(self):
        rc = app.main(["--json", "program",
                       os.path.join(self.tempdir, 'no.img'),
                       self._csv(146520000)])
        self.assertEqual(rc, 6)

    def test_driver_that_fails_to_construct_is_internal(self):
        class Broken:
            MODEL = "Broken"

            def __init__(self, pipe):
                raise RuntimeError("driver bug")
        with self.assertRaises(service_errors.InternalError) as cm:
            svc.blank_destination(Broken)
        self.assertIn("driver bug", cm.exception.message)
