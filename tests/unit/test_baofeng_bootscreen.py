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

"""Unit tests for the BF5RM boot-screen pure functions (no hardware)."""

import os
import struct
import tempfile

from tests.unit import base
from chirp import errors
from chirp.drivers import baofeng_uv17Pro as bs

try:
    from chirp import checksum
    _HAVE_CHECKSUM = True
except Exception:
    _HAVE_CHECKSUM = False


def _make_bmp(width, height, rows_rgb):
    """Build a 24-bit BMP (bottom-up) from top-to-bottom (r,g,b) rows."""
    row_sz = (width * 3 + 3) & ~3
    pixels = bytearray()
    for row in reversed(rows_rgb):            # BMP positive height = bottom-up
        line = bytearray()
        for (r, g, b) in row:
            line += bytes((b, g, r))          # stored BGR
        line += b'\x00' * (row_sz - len(line))
        pixels += line
    px_off = 54
    info = struct.pack('<IiiHHIIiiII', 40, width, height, 1, 24, 0,
                       len(pixels), 0, 0, 0, 0)
    fileh = b'BM' + struct.pack('<IHHI', px_off + len(pixels), 0, 0, px_off)
    return bytes(fileh + info + pixels)


class TestBootScreenPure(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()

    def _write(self, name, data):
        path = os.path.join(self.tempdir, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    # ---- _bs_packet framing / CRC -------------------------------------
    def test_packet_framing(self):
        payload = b'PROGRAM'
        pkt = bs._bs_packet(bs._BS_CMD_SHAKE, 0, payload)
        n = len(payload)
        self.assertEqual(pkt[0], bs._BS_FRAME_HDR)
        self.assertEqual(pkt[1], bs._BS_CMD_SHAKE)
        self.assertEqual((pkt[2] << 8) | pkt[3], 0)      # pkg_id
        self.assertEqual((pkt[4] << 8) | pkt[5], n)      # length
        self.assertEqual(pkt[6:6 + n], payload)
        self.assertEqual(len(pkt), 6 + n + 2)

    def test_packet_crc_is_self_consistent(self):
        if not _HAVE_CHECKSUM:
            self.skipTest("checksum module unavailable")
        payload = b'\x01\x02\x03\x04'
        pkt = bs._bs_packet(bs._BS_CMD_WRITE, 7, payload)
        n = len(payload)
        crc = checksum.crc16_xmodem(bytes(pkt[1:6 + n]))
        self.assertEqual(pkt[6 + n], (crc >> 8) & 0xFF)
        self.assertEqual(pkt[6 + n + 1], crc & 0xFF)

    # ---- _bs_read_bmp: valid --------------------------------------------
    def test_read_bmp_roundtrip_colors(self):
        rows = [[(255, 0, 0), (0, 255, 0)],
                [(0, 0, 255), (10, 20, 30)]]
        path = self._write('ok.bmp', _make_bmp(2, 2, rows))
        got, w, h = bs._bs_read_bmp(path)
        self.assertEqual((w, h), (2, 2))
        self.assertEqual(got, rows)

    # ---- _bs_read_bmp: malformed inputs all raise RadioError -----------
    def test_read_bmp_not_a_bmp(self):
        path = self._write('x.bmp', b'not a bmp at all')
        self.assertRaises(errors.RadioError, bs._bs_read_bmp, path)

    def test_read_bmp_truncated_header(self):
        path = self._write('t.bmp', b'BM' + b'\x00' * 5)
        self.assertRaises(errors.RadioError, bs._bs_read_bmp, path)

    def test_read_bmp_wrong_bpp(self):
        data = bytearray(_make_bmp(2, 2, [[(0, 0, 0), (0, 0, 0)],
                                          [(0, 0, 0), (0, 0, 0)]]))
        struct.pack_into('<H', data, 28, 8)      # bpp = 8
        path = self._write('b.bmp', bytes(data))
        self.assertRaises(errors.RadioError, bs._bs_read_bmp, path)

    def test_read_bmp_oversize_dimensions_raise(self):
        # Header declares a huge width; must be rejected, not looped over.
        data = bytearray(_make_bmp(2, 2, [[(0, 0, 0), (0, 0, 0)],
                                          [(0, 0, 0), (0, 0, 0)]]))
        struct.pack_into('<i', data, 18, 100000)     # width
        struct.pack_into('<i', data, 22, 100000)     # height
        path = self._write('big.bmp', bytes(data))
        with self.assertRaises(errors.RadioError):
            bs._bs_read_bmp(path)

    def test_read_bmp_inconsistent_dimensions_raise(self):
        # In-range dims but no pixel data -> must raise, not IndexError.
        data = bytearray(_make_bmp(2, 2, [[(0, 0, 0), (0, 0, 0)],
                                          [(0, 0, 0), (0, 0, 0)]]))
        struct.pack_into('<i', data, 18, 100)        # width 100
        struct.pack_into('<i', data, 22, 100)        # height 100
        path = self._write('bad.bmp', bytes(data))   # payload still tiny
        with self.assertRaises(errors.RadioError):
            bs._bs_read_bmp(path)

    # ---- _bs_rows_to_rgb565 --------------------------------------------
    def test_rows_to_rgb565_known_values(self):
        # red=0xF800, green=0x07E0, blue=0x001F ; little-endian byte order.
        out = bs._bs_rows_to_rgb565([[(255, 0, 0), (0, 255, 0), (0, 0, 255)]])
        self.assertEqual(out, b'\x00\xf8' + b'\xe0\x07' + b'\x1f\x00')

    # ---- _bs_scale_nn ---------------------------------------------------
    def test_scale_nn_upscales(self):
        rows = [[(1, 1, 1), (2, 2, 2)],
                [(3, 3, 3), (4, 4, 4)]]
        out = bs._bs_scale_nn(rows, 2, 2, 4, 4)
        self.assertEqual(len(out), 4)
        self.assertTrue(all(len(r) == 4 for r in out))
        self.assertEqual(out[0][0], (1, 1, 1))
        self.assertEqual(out[3][3], (4, 4, 4))

    # ---- _bs_image_to_rgb565: scale + pad to the frame size ------------
    def test_image_to_rgb565_scales_and_pads(self):
        # A 3x2 BMP must come out as exactly the display frame, chunk-aligned.
        rows = [[(255, 0, 0), (0, 255, 0), (0, 0, 255)],
                [(0, 0, 0), (128, 128, 128), (255, 255, 255)]]
        path = self._write('s.bmp', _make_bmp(3, 2, rows))
        data = bs._bs_image_to_rgb565(path)
        self.assertEqual(len(data), bs._BS_WIDTH * bs._BS_HEIGHT * 2)
        self.assertEqual(len(data) % bs._BS_CHUNK, 0)

    def test_image_to_rgb565_bad_file_raises_radioerror(self):
        path = self._write('junk.bmp', b'\x00\x01\x02\x03')
        self.assertRaises(errors.RadioError, bs._bs_image_to_rgb565, path)
