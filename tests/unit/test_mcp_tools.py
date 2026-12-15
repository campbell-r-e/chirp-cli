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
import time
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
IMG_5RM = os.path.join(os.path.dirname(__file__), '..', 'images',
                       'Baofeng_5RM.img')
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
        tools._ensure_ready()       # load the drivers, as the server does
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
        self.sent = os.path.join(self.tempdir, 'sent.img')
        self.sent_ready = False

        def fake_sync_out(radio):
            # What the radio now holds: exactly what was sent.
            radio.save_mmap(self.sent)
            self.sent_ready = True
        self.sync_out = mock.patch.object(
            rclass, 'sync_out', autospec=True,
            side_effect=fake_sync_out).start()

        def fake_sync_in(radio):
            if self.sent_ready:
                radio.load_mmap(self.sent)
                return
            # The radio's "current state": differs from the file on disk
            # (cur.img) by one channel, as a real download would.
            radio.load_mmap(IMG)
            self.edit_channel(radio)
        self.sync_in = mock.patch.object(
            rclass, 'sync_in', fake_sync_in).start()
        mock.patch.object(directory.get_radio(BOOT_MODEL), 'sync_in',
                          lambda radio: radio.load_mmap(IMG_5RM)).start()
        self.img = self.path('cur.img')
        shutil.copy(IMG, self.img)
        # What the radio really holds, fetched with the `download` tool: the
        # restore point for raw writes.
        self.dl = self.path('dl.img')
        self.ok(self.tools.download(MODEL, "loop://", self.dl))
        self.dl_5rm = self.path('dl5rm.img')
        self.ok(self.tools.download(BOOT_MODEL, "loop://", self.dl_5rm))
        self.open_serial.reset_mock()

    @staticmethod
    def edit_channel(radio, freq=147000000):
        mem = radio.get_memory(5)
        mem.empty = False
        mem.freq = freq
        mem.name = "EDIT"
        radio.set_memory(mem)

    def edit_file(self, path, freq=148000000):
        """Change a file's contents but keep it a valid image."""
        radio = directory.get_radio_by_image(path)
        self.edit_channel(radio, freq)
        radio.save_mmap(path)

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

    def test_query_indianahamradio(self):
        out = self.path('iha.csv')
        with mock.patch(
                'chirp.services.indianahamradio.indianahamradio_to_csv',
                return_value={"output": out, "count": 0}) as q:
            d = self.ok(self.tools.query_indianahamradio(
                out, county="Delaware", bands="2m", modes="fm",
                clubs_only=True))
        self.assertEqual(d["count"], 0)
        kw = q.call_args.kwargs
        self.assertEqual(kw["county"], "Delaware")
        self.assertEqual(kw["modes"], ["FM"])
        self.assertTrue(kw["confirmed_only"])

    def test_query_indianahamradio_carries_stale_and_inference(self):
        import json as _json
        import requests
        from chirp.services import indianahamradio as iha
        with open(os.path.join(os.path.dirname(__file__),
                               'iha-listing.json')) as f:
            listing = _json.load(f)
        resp = mock.Mock(status_code=200, headers={})
        resp.json.return_value = listing
        cache = self.path('iha-cache')
        os.makedirs(cache)
        with mock.patch.object(iha, 'cache_dir', return_value=cache):
            with mock.patch('requests.get', return_value=resp):
                d = self.ok(self.tools.query_indianahamradio(
                    self.path('a.csv')))
            self.assertFalse(d["stale"])
            self.assertEqual(d["offset_inferred"], 2)
            old = time.time() - 40 * 3600
            os.utime(os.path.join(cache, 'listingExport.json'), (old, old))
            with mock.patch('requests.get', side_effect=(
                    requests.exceptions.ConnectionError("down"))):
                d = self.ok(self.tools.query_indianahamradio(
                    self.path('b.csv')))
        self.assertTrue(d["stale"])
        self.assertEqual(d["stale_reason"], "network_error")
        self.assertGreater(d["cache_age_hours"], 39)

    def test_query_indianahamradio_refuses_overwrite(self):
        open(self.path('y.csv'), 'w').close()
        with mock.patch(
                'chirp.services.indianahamradio.indianahamradio_to_csv') as q:
            self.err(self.tools.query_indianahamradio(self.path('y.csv')),
                     "usage")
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
        self.assertIn("2 channel(s)", d["summary"])
        self.assertIn(MODEL, d["summary"])
        self.assertIn("loop://", d["summary"])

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
        pv = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img, self.dl))
        self.assertTrue(pv["dry_run"])
        self.assertEqual(pv["backup_source"], "radio_download")
        self.assertEqual(pv["backup"], os.path.realpath(self.dl))
        self.sync_out.assert_not_called()
        d = self.ok(self.tools.upload_image(pv["plan_id"]))
        self.assertTrue(d["uploaded"])
        self.sync_out.assert_called_once()
        self.assertEqual(d["backup"], os.path.realpath(self.dl))
        self.assertEqual(d["backup_source"], "radio_download")
        self.assertIn(MODEL, d["summary"])
        self.assertIn("loop://", d["summary"])

    def test_upload_image_guards(self):
        self.err(self.tools.upload_image("nope"))
        pid = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img, self.dl))["plan_id"]
        with open(self.img, 'ab') as f:
            f.write(b'x')
        self.err(self.tools.upload_image(pid), "validation")
        shutil.copy(IMG, self.img)
        pid = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img, self.dl))["plan_id"]
        self.clock.now += 700
        self.err(self.tools.upload_image(pid), "usage")
        self.sync_out.assert_not_called()
        self.open_serial.assert_not_called()

    def test_upload_preview_rejects_mismatched_image(self):
        self.err(self.tools.upload_image_preview(
            BOOT_MODEL, "loop://", self.img, self.dl_5rm), "usage")

    def bmp(self):
        p = self.path('logo.bmp')
        with open(p, 'wb') as f:
            f.write(_make_bmp(300, 200))
        return p

    def test_bootscreen_happy_path(self):
        pv = self.ok(self.tools.bootscreen_preview(
            BOOT_MODEL, "loop://", self.bmp(), self.dl_5rm))
        self.assertEqual(pv["backup_source"], "radio_download")
        self.assertEqual(pv["bytes"], 160 * 128 * 2)
        with mock.patch.object(baofeng_uv17Pro,
                               "_upload_boot_screen") as up:
            self.open_serial.assert_not_called()
            d = self.ok(self.tools.bootscreen_upload(pv["plan_id"]))
        self.assertTrue(d["uploaded"])
        self.assertEqual(d["backup"], os.path.realpath(self.dl_5rm))
        self.assertIn("logo.bmp", d["summary"])
        up.assert_called_once()

    def test_bootscreen_guards(self):
        with mock.patch.object(baofeng_uv17Pro,
                               "_upload_boot_screen") as up:
            self.err(self.tools.bootscreen_upload("nope"))
            pid = self.ok(self.tools.bootscreen_preview(
                BOOT_MODEL, "loop://", self.bmp(), self.dl_5rm))["plan_id"]
            with open(self.path('logo.bmp'), 'wb') as f:
                f.write(_make_bmp(10, 10))
            self.err(self.tools.bootscreen_upload(pid), "validation")
            self.err(self.tools.bootscreen_upload(pid), "usage")
        up.assert_not_called()
        self.open_serial.assert_not_called()


class TestRestoreBackupRequired(McpBase):
    """A raw restore or boot-screen upload needs a recent radio download."""

    def previews(self, backup):
        return [
            self.tools.upload_image_preview(MODEL, "loop://", self.img,
                                            backup),
            self.tools.bootscreen_preview(MODEL, "loop://", self.img,
                                          backup)]

    def assert_refused(self, results, code="usage"):
        for r in results:
            self.err(r, code)
        self.assertEqual(self.tools.store._plans, {})
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_missing_backup_refused(self):
        self.assert_refused(self.previews(None))
        self.assert_refused(self.previews(""))
        self.assert_refused(self.previews(self.path("nope.img")))

    def test_stale_backup_refused(self):
        old = time.time() - 31 * 60
        os.utime(self.dl, (old, old))
        results = self.previews(self.dl)
        self.assertIn("minutes old", results[0]["error"]["message"])
        self.assert_refused(results)

    def test_backup_just_inside_window_accepted(self):
        recent = time.time() - 29 * 60
        os.utime(self.dl, (recent, recent))
        self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img, self.dl))

    def test_mismatched_backup_refused(self):
        self.assert_refused(self.previews(self.dl_5rm))

    def test_fresh_copy_of_a_non_downloaded_image_refused(self):
        copy = self.path("copy.img")
        shutil.copy(IMG, copy)      # new mtime, valid image, never downloaded
        results = self.previews(copy)
        self.assertIn("download", results[0]["error"]["message"])
        self.assert_refused(results)

    def test_backup_from_another_session_refused(self):
        self.tools = tools.Tools(plans.PlanStore(clock=self.clock))
        self.assert_refused(self.previews(self.dl))

    def test_downloaded_file_edited_afterward_refused(self):
        self.edit_file(self.dl)     # still a valid image, hash differs
        results = self.previews(self.dl)
        self.assertIn("changed after", results[0]["error"]["message"])
        self.assert_refused(results)

    def test_byte_identical_copy_of_upload_image_refused(self):
        same = self.path("same.img")
        rclass = directory.get_radio(MODEL)
        with mock.patch.object(rclass, 'sync_in',
                               lambda radio: radio.load_mmap(IMG)):
            self.ok(self.tools.download(MODEL, "loop://", same))
        self.open_serial.reset_mock()
        upload = self.path("upload.img")
        shutil.copy(same, upload)
        results = [self.tools.upload_image_preview(MODEL, "loop://",
                                                   upload, same)]
        self.assertIn("same contents", results[0]["error"]["message"])
        self.assert_refused(results)

    def test_failed_download_is_not_recorded(self):
        out = self.path("fail.img")
        rclass = directory.get_radio(MODEL)
        with mock.patch.object(rclass, 'sync_in',
                               side_effect=RuntimeError("boom")):
            self.err(self.tools.download(MODEL, "loop://", out), "hardware")
        self.assertIsNone(self.tools._downloads.get(out))
        self.open_serial.reset_mock()
        self.assert_refused(self.previews(out))

    def test_garbage_backup_refused(self):
        bad = self.path("bad.img")
        with open(bad, "wb") as f:
            f.write(b"not a radio image")
        self.assert_refused(self.previews(bad))

    def test_backup_same_file_as_image_refused(self):
        self.assert_refused(self.previews(self.img))
        link = self.path("link.img")
        os.symlink(self.img, link)
        self.assert_refused(self.previews(link))

    def test_backup_changed_after_preview_refused(self):
        pid = self.ok(self.tools.upload_image_preview(
            MODEL, "loop://", self.img, self.dl))["plan_id"]
        with open(self.dl, "ab") as f:
            f.write(b"x")
        e = self.err(self.tools.upload_image(pid), "validation")
        self.assertEqual(e["details"][0]["reason"], "file_changed")
        self.sync_out.assert_not_called()
        self.open_serial.assert_not_called()

    def test_boot_backup_changed_after_preview_refused(self):
        bmp = self.path("logo.bmp")
        with open(bmp, "wb") as f:
            f.write(_make_bmp(40, 40))
        pid = self.ok(self.tools.bootscreen_preview(
            BOOT_MODEL, "loop://", bmp, self.dl_5rm))["plan_id"]
        with open(self.dl_5rm, "ab") as f:
            f.write(b"x")
        with mock.patch.object(baofeng_uv17Pro,
                               "_upload_boot_screen") as up:
            self.err(self.tools.bootscreen_upload(pid), "validation")
        up.assert_not_called()


class TestHashBeforePreview(McpBase):
    """A file changing while a preview runs must not yield a plan."""

    def test_program_dry_run_input_changed_during_preview(self):
        prop = self.csv(146520000)
        real = tools.program_service.program_channels

        def mutate(*a, **k):
            out = real(*a, **k)
            self.csv(446000000, name='prop.csv')
            return out
        with mock.patch.object(tools.program_service, 'program_channels',
                               mutate):
            e = self.err(self.tools.program_dry_run(self.img, prop, MODEL,
                                                    "loop://"),
                         "validation")
        self.assertEqual(e["details"][0]["reason"], "file_changed")
        self.assertEqual(self.tools.store._plans, {})

    def test_upload_preview_input_changed_during_preview(self):
        from chirp.cli.commands import upload
        real = upload.cmd_upload

        def mutate(args):
            out = real(args)
            with open(self.dl, "ab") as f:
                f.write(b"x")
            return out
        with mock.patch.object(upload, 'cmd_upload', mutate):
            self.err(self.tools.upload_image_preview(
                MODEL, "loop://", self.img, self.dl), "validation")
        self.assertEqual(self.tools.store._plans, {})

    def test_bootscreen_preview_input_changed_during_preview(self):
        from chirp.cli.commands import bootscreen
        bmp = self.path("logo.bmp")
        with open(bmp, "wb") as f:
            f.write(_make_bmp(40, 40))
        real = bootscreen.cmd_upload

        def mutate(args):
            out = real(args)
            with open(bmp, "wb") as f:
                f.write(_make_bmp(41, 41))
            return out
        with mock.patch.object(bootscreen, 'cmd_upload', mutate):
            self.err(self.tools.bootscreen_preview(
                BOOT_MODEL, "loop://", bmp, self.dl_5rm), "validation")
        self.assertEqual(self.tools.store._plans, {})


class TestBackupDirChecked(McpBase):
    def dry(self, backup_dir):
        return self.tools.program_dry_run(
            self.img, self.csv(146520000), MODEL, "loop://", backup_dir)

    def test_missing_dir_refused(self):
        self.err(self.dry(self.path("nodir")), "usage")
        self.assertEqual(self.tools.store._plans, {})

    def test_file_instead_of_dir_refused(self):
        self.err(self.dry(self.img), "usage")

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid")
                                         and os.geteuid() == 0),
                     "needs a non-root POSIX user")
    def test_unwritable_dir_refused(self):
        ro = self.path("ro")
        os.mkdir(ro, 0o500)
        self.addCleanup(os.chmod, ro, 0o700)
        self.err(self.dry(ro), "usage")

    def test_unwritable_dir_refused_via_access(self):
        real = os.access
        target = os.path.realpath(self.tempdir)

        def access(path, mode, *args, **kwargs):
            # tools.os is the real os module, so a blanket patch would
            # also break every other os.access call made meanwhile
            if mode == os.W_OK and os.path.realpath(path) == target:
                return False
            return real(path, mode, *args, **kwargs)
        with mock.patch.object(tools.os, "access", access):
            self.err(self.dry(self.tempdir), "usage")

    def test_existing_planned_backup_name_refused(self):
        with mock.patch.object(radio_io, 'backup_timestamp',
                               return_value="T"):
            clash = self.path(radio_io.backup_name(MODEL, "T"))
            open(clash, "wb").close()
            self.err(self.dry(self.tempdir), "usage")

    def test_good_dir_accepted_and_reported(self):
        d = self.ok(self.dry(self.tempdir))
        self.assertEqual(d["backup_dir"], os.path.realpath(self.tempdir))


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
        self.assertEqual(sorted(os.listdir(self.tempdir)),
                         ['cur.img', 'dl.img', 'dl5rm.img'])


class TestPlanStore(unittest.TestCase):
    def test_ttl_and_purge(self):
        clock = _Clock()
        store = plans.PlanStore(ttl=10, clock=clock)
        with tempfile.NamedTemporaryFile() as f:
            f.write(b'a')
            f.flush()
            pid = store.create("k", {}, store.snapshot({"f": f.name}))
            clock.now += 11
            store.create("k", {}, store.snapshot({"f": f.name}))
            # ...which purged the old one
            self.assertEqual(len(store._plans), 1)
            self.assertGreaterEqual(len(pid), 20)
            with self.assertRaises(plans.PlanError):
                store.consume(pid, "k")
