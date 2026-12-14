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

"""Regression tests for chirp.cli.radio_io serial-pipe setup."""

from unittest import mock

from tests.unit import base
from chirp.cli import radio_io
from chirp.cli.output import CliError


class _BarePipe:
    """Stand-in for a plain serial.Serial: no ``log`` method."""


class _TracingPipe:
    """Stand-in for a pipe that already logs (e.g. the GUI's SerialTrace)."""

    def __init__(self):
        self.messages = []

    def log(self, message):
        self.messages.append(message)


class TestAttachLog(base.BaseTest):
    def test_bare_pipe_gets_a_working_noop_log(self):
        # Drivers in the baofeng_uv17Pro family (UV-5RM, etc.) call
        # pipe.log(...) unconditionally; a bare serial.Serial has no such
        # method and would raise AttributeError mid-clone. _attach_log must
        # give it a callable that swallows the message.
        pipe = _BarePipe()
        self.assertFalse(hasattr(pipe, "log"))
        radio_io._attach_log(pipe)
        self.assertTrue(callable(pipe.log))
        # Must not raise.
        self.assertIsNone(pipe.log("Sending request for 0x0000"))

    def test_existing_log_is_preserved(self):
        pipe = _TracingPipe()
        radio_io._attach_log(pipe)
        pipe.log("hello")
        self.assertEqual(pipe.messages, ["hello"])


class TestResolveRadioClass(base.BaseTest):
    def test_unknown_model_is_not_found(self):
        with self.assertRaises(CliError) as cm:
            radio_io.resolve_radio_class("No Such Radio")
        self.assertEqual(cm.exception.code, "not_found")
        self.assertEqual(cm.exception.exit_code, 6)

    def test_driver_failure_is_internal_with_real_message(self):
        with mock.patch.object(radio_io.directory, "get_radio",
                               side_effect=ImportError("boom in driver")), \
             mock.patch.dict(radio_io.directory.DRV_TO_RADIO,
                             {"Fake_Model": object}):
            with self.assertRaises(CliError) as cm:
                radio_io.resolve_radio_class("Fake_Model")
        self.assertEqual(cm.exception.code, "internal")
        self.assertEqual(cm.exception.exit_code, 1)
        self.assertIn("boom in driver", cm.exception.message)
