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
import struct
import tempfile
from unittest import mock

from tests.unit import base
from chirp import errors
from chirp.cli import app
from chirp.cli.commands import bootscreen
from chirp.cli.output import CliError, EXIT_NOTFOUND
from chirp.drivers import baofeng_uv17Pro

SUPPORTED = "Baofeng_5RM"        # BF5RM family: 160x128 boot screen
UNSUPPORTED = "Baofeng_UV-5R"
RGB565_BYTES = 160 * 128 * 2     # target frame size


def _make_bmp(width, height, color=(10, 20, 30)):
    """Build a 24-bit BMP of a solid color, no external deps (Pillow-free).

    Using a BMP exercises the driver's native, dependency-light image path,
    so these tests run even where Pillow isn't installed (the tox unit env).
    """
    row_sz = (width * 3 + 3) & ~3
    r, g, b = color
    row = (bytes((b, g, r)) * width).ljust(row_sz, b'\x00')
    pixels = row * height
    px_off = 54
    info = struct.pack('<IiiHHIIiiII', 40, width, height, 1, 24, 0,
                       len(pixels), 0, 0, 0, 0)
    fileh = b'BM' + struct.pack('<IHHI', px_off + len(pixels), 0, 0, px_off)
    return fileh + info + pixels


class TestCliBootscreen(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.parser = app.build_parser()
        self.tempdir = tempfile.mkdtemp()
        self.img = os.path.join(self.tempdir, "logo.bmp")
        # Deliberately the WRONG size, to prove auto-scaling to 160x128.
        with open(self.img, "wb") as f:
            f.write(_make_bmp(300, 200))

    def _run(self, *argv):
        args = self.parser.parse_args(["--json", "bootscreen", *argv])
        return args.func(args)

    def test_info_supported(self):
        d = self._run("info", "--radio", SUPPORTED)
        self.assertTrue(d["boot_screen"])
        self.assertEqual(d["target_size"], {"width": 160, "height": 128})

    def test_info_unsupported(self):
        d = self._run("info", "--radio", UNSUPPORTED)
        self.assertFalse(d["boot_screen"])

    def test_dry_run_autoscales_and_touches_no_hardware(self):
        with mock.patch.object(bootscreen.radio_io, "open_serial") as opn, \
             mock.patch.object(baofeng_uv17Pro, "_upload_boot_screen") as up:
            d = self._run("upload", "--radio", SUPPORTED, "--port",
                          "/dev/null", "--image", self.img)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["target_size"], {"width": 160, "height": 128})
        self.assertEqual(d["bytes"], RGB565_BYTES)
        opn.assert_not_called()
        up.assert_not_called()

    def test_upload_unsupported_model_is_not_found(self):
        with self.assertRaises(CliError) as cm:
            self._run("upload", "--radio", UNSUPPORTED, "--port", "/dev/null",
                      "--image", self.img)
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_upload_missing_image_is_not_found(self):
        with self.assertRaises(CliError) as cm:
            self._run("upload", "--radio", SUPPORTED, "--port", "/dev/null",
                      "--image", os.path.join(self.tempdir, "nope.png"))
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_confirm_invokes_driver_upload_with_scaled_bytes(self):
        fake_pipe = mock.MagicMock()
        with mock.patch.object(bootscreen.radio_io, "open_serial",
                               return_value=fake_pipe), \
             mock.patch.object(baofeng_uv17Pro, "_upload_boot_screen") as up:
            d = self._run("upload", "--radio", SUPPORTED, "--port",
                          "/dev/null", "--image", self.img, "--confirm")
        self.assertTrue(d["uploaded"])
        up.assert_called_once()
        _radio, data = up.call_args[0]
        self.assertEqual(len(data), RGB565_BYTES)
        fake_pipe.close.assert_called_once()

    def test_failed_upload_still_closes_port(self):
        fake_pipe = mock.MagicMock()
        with mock.patch.object(bootscreen.radio_io, "open_serial",
                               return_value=fake_pipe), \
             mock.patch.object(baofeng_uv17Pro, "_upload_boot_screen",
                               side_effect=errors.RadioError("no ack")):
            with self.assertRaises(CliError):
                self._run("upload", "--radio", SUPPORTED, "--port",
                          "/dev/null", "--image", self.img, "--confirm")
        fake_pipe.close.assert_called_once()


class TestBootscreenContract(base.BaseTest):
    def test_driver_still_exposes_every_name_warble_uses(self):
        import importlib
        mod = importlib.import_module(bootscreen._DRIVER_MODULES[0])
        for name in (bootscreen._FAMILY_NAME,
                     *bootscreen._API_NAMES.values()):
            self.assertTrue(hasattr(mod, name), "driver lost %s" % name)

    def test_missing_name_is_internal_not_unsupported(self):
        rclass = baofeng_uv17Pro.BF5RM
        saved = baofeng_uv17Pro._BS_WIDTH
        del baofeng_uv17Pro._BS_WIDTH
        try:
            with self.assertRaises(CliError) as cm:
                bootscreen._bootscreen_api(rclass)
        finally:
            baofeng_uv17Pro._BS_WIDTH = saved
        self.assertEqual(cm.exception.code, "internal")
        self.assertEqual(cm.exception.exit_code, 1)
        self.assertIn("_BS_WIDTH missing", cm.exception.message)
        self.assertIn(rclass.MODEL, cm.exception.message)

    def test_unrelated_model_is_none(self):
        from chirp.drivers import uv5r
        self.assertIsNone(bootscreen._bootscreen_api(uv5r.BaofengUV5R))
