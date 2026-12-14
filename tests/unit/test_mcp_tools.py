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

"""Tool tests for the MCP server. Radios, serial and the network are mocked;
nothing here can open a real port."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import serial

from tests.unit import base
from tests.unit.test_cli_bootscreen import _make_bmp
from chirp import chirp_common, directory
from chirp.cli import radio_io
from chirp.drivers import baofeng_uv17Pro, generic_csv
from chirp.mcp_server import plans, tools

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"
BOOT_MODEL = "Baofeng_5RM"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class McpBase(base.BaseTest):
    """Fakes every way to reach hardware; real ones raise."""

    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.addCleanup(mock.patch.stopall)
        self.clock = _Clock()
        self.tools = tools.Tools(plans.PlanStore(clock=self.clock))
        boom = AssertionError("a real serial port was opened")
        mock.patch.object(serial, 'Serial', side_effect=boom).start()
        mock.patch.object(serial, 'serial_for_url', side_effect=boom).start()
        self.pipe = mock.MagicMock(name='pipe')
        self.open_serial = mock.patch.object(
            radio_io, 'open_serial', return_value=self.pipe).start()
        rclass = directory.get_radio(MODEL)
        self.sync_out = mock.patch.object(rclass, 'sync_out').start()

        def fake_sync_in(radio):
            radio.load_mmap(IMG)
        self.sync_in = mock.patch.object(
            rclass, 'sync_in', fake_sync_in).start()
        self.img = self.path('cur.img')
        shutil.copy(IMG, self.img)

    def path(self, name):
        return os.path.join(self.tempdir, name)

    def csv(self, *freqs, name='prop.csv'):
        radio = generic_csv.CSVRadio(None)
        radio.clear()
        for i, freq in enumerate(freqs):
            m = chirp_common.Memory()
            m.number = i
            m.empty = False
            m.freq = freq
            m.name = "T%d" % i
            radio.set_memory(m)
        p = self.path(name)
        radio.save(p)
        return p

    def ok(self, result):
        self.assertEqual(result["status"], "ok", result)
        return result["data"]

    def err(self, result, code=None):
        self.assertEqual(result["status"], "error", result)
        if code:
            self.assertEqual(result["error"]["code"], code, result)
        return result["error"]


class TestReadOnlyTools(McpBase):
    def test_radios_list(self):
        d = self.ok(self.tools.radios_list("Baofeng_UV"))
        self.assertIn(MODEL, d["radios"])

    def test_radios_detect_mocked(self):
        rclass = directory.get_radio(MODEL)
        with mock.patch.object(rclass, 'detect_from_serial',
                               return_value=rclass, create=True):
            d = self.ok(self.tools.radios_detect(MODEL, "loop://"))
        self.assertEqual(d["class"], rclass.__name__)
        self.pipe.close.assert_called()

    def test_download(self):
        out = self.path('backup.img')
        d = self.ok(self.tools.download(MODEL, "loop://", out))
        self.assertEqual(d["output"], out)
        self.assertTrue(os.path.getsize(out) > 0)
        self.sync_out.assert_not_called()

    def test_download_refuses_overwrite(self):
        self.err(self.tools.download(MODEL, "loop://", self.img), "usage")
        self.open_serial.assert_not_called()

    def test_query_repeaterbook(self):
        out = self.path('rb.csv')
        with mock.patch('chirp.services.query.repeaterbook_to_csv',
                        return_value={"output": out, "count": 0}) as q:
            d = self.ok(self.tools.query_repeaterbook(
                "Indiana", out, bands="2m", modes="fm", service="gmrs"))
        self.assertEqual(d["count"], 0)
        kw = q.call_args.kwargs
        self.assertEqual(kw["state"], "Indiana")
        self.assertEqual(kw["modes"], ["FM"])
        self.assertEqual(kw["service"], "gmrs")

    def test_query_refuses_overwrite(self):
        open(self.path('x.csv'), 'w').close()
        with mock.patch('chirp.services.query.repeaterbook_to_csv') as q:
            self.err(self.tools.query_repeaterbook(
                "Indiana", self.path('x.csv')), "usage")
        q.assert_not_called()

    def test_channels_list_csv_and_img(self):
        c = self.csv(146520000, 446000000)
        self.assertEqual(self.ok(self.tools.channels_list(c))["count"], 2)
        self.ok(self.tools.channels_list(self.img))

    def test_channels_merge_and_refusal(self):
        c = self.csv(146520000)
        c2 = self.csv(446000000, name='b.csv')
        out = self.path('merged.csv')
        d = self.ok(self.tools.channels_merge(c, out, add=[c2]))
        self.assertEqual(d["count"], 2)
        self.err(self.tools.channels_merge(c, out, add=[c2]), "usage")

    def test_channels_validate(self):
        c = self.csv(146520000)
        self.assertEqual(
            self.ok(self.tools.channels_validate(c, MODEL))["errors"], 0)
        bad = self.csv(902500000, name='bad.csv')
        e = self.err(self.tools.channels_validate(bad, MODEL), "validation")
        self.assertTrue(e["details"])

    def test_stock(self):
        names = self.ok(self.tools.channels_list_stock())["stock"]
        self.assertTrue(names)
        out = self.path('stock.csv')
        d = self.ok(self.tools.channels_import_stock(names[0], out))
        self.assertEqual(d["output"], out)
        self.err(self.tools.channels_import_stock(names[0], out), "usage")
        self.err(self.tools.channels_import_stock("nope", self.path('n.csv')),
                 "not_found")

    def test_config_list_get(self):
        d = self.ok(self.tools.config_list(self.img, "basic."))
        self.assertTrue(d["settings"])
        g = self.ok(self.tools.config_get(self.img, "basic.beep"))
        self.assertEqual(g["setting"]["path"], "basic.beep")

    def test_bootscreen_info(self):
        self.assertTrue(
            self.ok(self.tools.bootscreen_info(BOOT_MODEL))["boot_screen"])
        self.assertFalse(
            self.ok(self.tools.bootscreen_info(MODEL))["boot_screen"])

    def test_program_dry_run_returns_plan_and_writes_nothing(self):
        before = open(self.img, 'rb').read()
        d = self.ok(self.tools.program_dry_run(
            self.img, self.csv(146520000), MODEL, "loop://"))
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["would_write"], 1)
        self.assertTrue(d["plan_id"])
        self.assertEqual(open(self.img, 'rb').read(), before)
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_error_envelope_for_validation(self):
        r = self.tools.program_dry_run(
            self.img, self.csv(146520000, 902500000), MODEL, "loop://")
        e = self.err(r, "validation")
        self.assertEqual(e["details"][0]["number"], 1)
        self.assertEqual(r["command"], "program.dry_run")

    def test_read_only_tools_never_open_a_port_for_writing(self):
        """Everything except download/detect (which read) stays off ports."""
        c = self.csv(146520000)
        self.tools.radios_list()
        self.tools.channels_list(c)
        self.tools.channels_validate(c, MODEL)
        self.tools.channels_list_stock()
        self.tools.config_list(self.img)
        self.tools.config_get(self.img, "basic.beep")
        self.tools.bootscreen_info(BOOT_MODEL)
        self.tools.program_dry_run(self.img, c, MODEL, "loop://")
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_download_and_detect_never_sync_out(self):
        self.tools.download(MODEL, "loop://", self.path('d.img'))
        self.sync_out.assert_not_called()


class TestProgramWrite(McpBase):
    def plan(self, *freqs):
        self.prop = self.csv(*(freqs or (146520000, 446000000)))
        d = self.ok(self.tools.program_dry_run(
            self.img, self.prop, MODEL, "loop://", self.tempdir))
        return d["plan_id"]

    def test_happy_path_hardware(self):
        pid = self.plan()
        d = self.ok(self.tools.program_write(pid))
        self.assertEqual(d["written"], 2)
        self.sync_out.assert_called_once()
        self.pipe.close.assert_called()
        self.assertTrue(os.path.exists(d["backup"]))
        self.assertTrue(os.path.basename(d["backup"]).startswith(
            "warble-backup-"))
        self.assertEqual(d["backup_source"], "input_image")
        self.assertIn("not a fresh read", d["backup_note"])

    def test_happy_path_image_only(self):
        self.prop = self.csv(146520000)
        pid = self.ok(self.tools.program_dry_run(
            self.img, self.prop))["plan_id"]
        d = self.ok(self.tools.program_write(pid))
        self.assertEqual(d["written"], 1)
        self.sync_out.assert_not_called()
        self.assertTrue(os.path.exists(d["backup"]))

    def test_unknown_plan_refused(self):
        self.err(self.tools.program_write("deadbeef"), "usage")
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_expired_plan_refused(self):
        pid = self.plan()
        self.clock.now += 601
        e = self.err(self.tools.program_write(pid), "usage")
        self.assertEqual(e["details"][0]["reason"], "expired")
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_plan_is_single_use(self):
        pid = self.plan()
        self.ok(self.tools.program_write(pid))
        self.sync_out.reset_mock()
        e = self.err(self.tools.program_write(pid), "usage")
        self.assertEqual(e["details"][0]["reason"], "missing")
        self.sync_out.assert_not_called()

    def test_failed_write_still_burns_plan(self):
        pid = self.plan()
        self.sync_out.side_effect = RuntimeError("boom")
        self.err(self.tools.program_write(pid), "hardware")
        self.sync_out.side_effect = None
        self.sync_out.reset_mock()
        self.err(self.tools.program_write(pid))
        self.sync_out.assert_not_called()

    def test_changed_image_refused(self):
        pid = self.plan()
        with open(self.img, 'ab') as f:
            f.write(b'x')
        e = self.err(self.tools.program_write(pid), "validation")
        self.assertEqual(e["details"][0]["reason"], "file_changed")
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_changed_csv_refused(self):
        pid = self.plan()
        self.csv(146520000, 446000000, 147000000)   # rewrites prop.csv
        self.err(self.tools.program_write(pid), "validation")
        self.sync_out.assert_not_called()

    def test_deleted_input_refused(self):
        pid = self.plan()
        os.unlink(self.prop)
        self.err(self.tools.program_write(pid))
        self.sync_out.assert_not_called()

    def test_wrong_kind_of_plan_refused(self):
        pid = self.plan()
        self.err(self.tools.upload_image(pid))
        self.err(self.tools.bootscreen_upload(pid))
        self.sync_out.assert_not_called()

    def test_existing_backup_is_never_overwritten(self):
        pid = self.plan()
        with mock.patch.object(radio_io, 'backup_timestamp',
                               return_value="T"):
            clash = self.path(radio_io.backup_name(MODEL, "T"))
            with open(clash, 'wb') as f:
                f.write(b'restore point')
            self.err(self.tools.program_write(pid), "usage")
        self.assertEqual(open(clash, 'rb').read(), b'restore point')
        self.sync_out.assert_not_called()


class TestUploadAndBootscreen(McpBase):
    def test_upload_image_happy_path(self):
        pv = self.ok(self.tools.upload_image_preview(MODEL, "loop://",
                                                     self.img))
        self.assertTrue(pv["dry_run"])
        self.sync_out.assert_not_called()
        d = self.ok(self.tools.upload_image(pv["plan_id"]))
        self.assertTrue(d["uploaded"])
        self.sync_out.assert_called_once()
        self.assertIsNone(d["backup"])
        self.assertTrue(d["backup_note"])

    def test_upload_image_guards(self):
        self.err(self.tools.upload_image("nope"))
        pid = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img))["plan_id"]
        with open(self.img, 'ab') as f:
            f.write(b'x')
        self.err(self.tools.upload_image(pid), "validation")
        shutil.copy(IMG, self.img)
        pid = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img))["plan_id"]
        self.clock.now += 700
        self.err(self.tools.upload_image(pid), "usage")
        self.sync_out.assert_not_called()
        self.open_serial.assert_not_called()

    def test_upload_preview_rejects_mismatched_image(self):
        self.err(self.tools.upload_image_preview(
            BOOT_MODEL, "loop://", self.img), "usage")

    def bmp(self):
        p = self.path('logo.bmp')
        with open(p, 'wb') as f:
            f.write(_make_bmp(300, 200))
        return p

    def test_bootscreen_happy_path(self):
        pv = self.ok(self.tools.bootscreen_preview(
            BOOT_MODEL, "loop://", self.bmp()))
        self.assertEqual(pv["bytes"], 160 * 128 * 2)
        with mock.patch.object(baofeng_uv17Pro,
                               "_upload_boot_screen") as up:
            self.open_serial.assert_not_called()
            d = self.ok(self.tools.bootscreen_upload(pv["plan_id"]))
        self.assertTrue(d["uploaded"])
        up.assert_called_once()

    def test_bootscreen_guards(self):
        with mock.patch.object(baofeng_uv17Pro,
                               "_upload_boot_screen") as up:
            self.err(self.tools.bootscreen_upload("nope"))
            pid = self.ok(self.tools.bootscreen_preview(
                BOOT_MODEL, "loop://", self.bmp()))["plan_id"]
            with open(self.path('logo.bmp'), 'wb') as f:
                f.write(_make_bmp(10, 10))
            self.err(self.tools.bootscreen_upload(pid), "validation")
            self.err(self.tools.bootscreen_upload(pid), "usage")
        up.assert_not_called()
        self.open_serial.assert_not_called()


class TestConfigSet(McpBase):
    def test_edits_image_only_and_backs_up(self):
        before = self.ok(self.tools.config_get(self.img, "basic.beep"))
        old = before["setting"]["value"]
        d = self.ok(self.tools.config_set(self.img, "basic.beep",
                                          "off" if old else "on"))
        self.assertEqual(d["old"], old)
        self.assertEqual(d["new"], not old)
        self.assertTrue(d["written"])
        self.assertEqual(open(d["backup"], 'rb').read(),
                         open(IMG, 'rb').read())
        after = self.ok(self.tools.config_get(self.img, "basic.beep"))
        self.assertEqual(after["setting"]["value"], not old)
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_invalid_value_changes_nothing(self):
        before = open(self.img, 'rb').read()
        self.err(self.tools.config_set(self.img, "basic.beep", "maybe"),
                 "validation")
        self.assertEqual(open(self.img, 'rb').read(), before)
        self.assertEqual(os.listdir(self.tempdir), ['cur.img'])


class TestPlanStore(unittest.TestCase):
    def test_ttl_and_purge(self):
        clock = _Clock()
        store = plans.PlanStore(ttl=10, clock=clock)
        with tempfile.NamedTemporaryFile() as f:
            f.write(b'a')
            f.flush()
            pid = store.create("k", {}, {"f": f.name})
            clock.now += 11
            store.create("k", {}, {"f": f.name})     # purges the old one
            self.assertEqual(len(store._plans), 1)
            with self.assertRaises(plans.PlanError):
                store.consume(pid, "k")
