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

"""Read-back verification after a write. No real serial port is ever opened."""

import asyncio
import inspect
import os
import shutil
import tempfile
import types
from unittest import mock

import serial

from tests.unit import base
from chirp import chirp_common, directory, errors
from chirp.cli import app, radio_io
from chirp.cli.output import CliError, EXIT_HARDWARE
from chirp.drivers import generic_csv
from chirp.mcp_server import plans, server, tools
from chirp.services import verify as verify_service

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class VerifyBase(base.BaseTest):
    """A fake radio: sync_out records what was sent, sync_in returns it."""

    def setUp(self):
        super().setUp()
        tools._ensure_ready()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.addCleanup(mock.patch.stopall)
        boom = AssertionError("a real serial port was opened")
        mock.patch.object(serial, 'Serial', side_effect=boom).start()
        mock.patch.object(serial, 'serial_for_url', side_effect=boom).start()
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)
        self.sent = os.path.join(self.tempdir, 'sent.img')
        self.tamper = None
        self.sync_in_error = None
        self.open_error_on = None      # fail the Nth open_serial call
        self.pipes = []
        rclass = directory.get_radio(MODEL)

        def sync_out(radio):
            radio.save_mmap(self.sent)

        def sync_in(radio):
            if self.sync_in_error:
                raise errors.RadioError(self.sync_in_error)
            radio.load_mmap(
                self.sent if os.path.exists(self.sent) else IMG)
            if self.tamper:
                self.tamper(radio)

        def open_serial(port, baud):
            if self.open_error_on == len(self.pipes) + 1:
                self.pipes.append(None)
                raise CliError("cannot open serial port", code="hardware")
            pipe = mock.MagicMock(name='pipe')
            self.pipes.append(pipe)
            return pipe

        self.sync_out = mock.patch.object(
            rclass, 'sync_out', autospec=True, side_effect=sync_out).start()
        self.sync_in = mock.patch.object(
            rclass, 'sync_in', autospec=True, side_effect=sync_in).start()
        mock.patch.object(radio_io, 'open_serial',
                          side_effect=open_serial).start()

    def csv(self, *freqs):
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

    def program(self, *extra, freqs=(146520000, 446000000)):
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv(*freqs),
             "--radio", MODEL, "--port", "loop://", "--confirm",
             "--backup", os.path.join(self.tempdir, 'b.img'), *extra])
        return args.func(args)

    def assert_all_closed(self):
        self.assertTrue(self.pipes)
        for pipe in self.pipes:
            if pipe is not None:
                pipe.close.assert_called_once()


class TestProgramVerify(VerifyBase):
    def test_verify_ok(self):
        data = self.program()
        self.assertEqual(data["verify"]["status"], "ok")
        self.assertEqual(data["verify"]["checked"], 2)
        self.assertEqual(data["verify"]["mismatches"], [])
        self.assertNotIn("warning", data)
        self.sync_in.assert_called_once()
        self.assertEqual(len(self.pipes), 2)      # write + read-back sessions
        self.assert_all_closed()

    def test_mismatch_is_hardware_error_exit_4(self):
        def tamper(radio):
            mem = radio.get_memory(1)
            mem.freq = 446500000
            radio.set_memory(mem)
        self.tamper = tamper
        with self.assertRaises(CliError) as cm:
            self.program()
        err = cm.exception
        self.assertEqual(err.code, "hardware")
        self.assertEqual(err.exit_code, EXIT_HARDWARE)
        self.assertIn("write completed", err.message)
        self.assertEqual(err.details[0]["backup"],
                         os.path.join(self.tempdir, 'b.img'))
        mism = [d for d in err.details if "field" in d]
        self.assertEqual(len(mism), 1)
        self.assertEqual((mism[0]["slot"], mism[0]["field"],
                          mism[0]["wrote"], mism[0]["read"]),
                         (1, "freq", 446000000, 446500000))
        self.assert_all_closed()

    def test_readback_open_failure_is_unreadable_exit_0(self):
        self.open_error_on = 2
        data = self.program()
        self.assertEqual(data["written"], 2)
        self.assertEqual(data["verify"]["status"], "unreadable")
        self.assertIn("cannot open serial port", data["verify"]["error"])
        self.assertIn("power-cycle", data["warning"].lower())
        self.assertIn("download", data["warning"])
        self.sync_in.assert_not_called()
        self.assert_all_closed()

    def test_readback_sync_in_failure_is_unreadable_and_closes(self):
        self.sync_in_error = "Unexpected response from radio"
        data = self.program()
        self.assertEqual(data["verify"]["status"], "unreadable")
        self.assertIn("Unexpected response", data["verify"]["error"])
        self.assertEqual(len(self.pipes), 2)
        self.assert_all_closed()

    def test_no_verify_is_skipped_and_never_reads_back(self):
        data = self.program("--no-verify")
        self.assertEqual(data["verify"]["status"], "skipped")
        self.sync_in.assert_not_called()
        self.assertEqual(len(self.pipes), 1)
        self.assert_all_closed()

    def test_write_failure_still_closes_port(self):
        self.sync_out.side_effect = RuntimeError("link dropped")
        with self.assertRaises(CliError):
            self.program()
        self.sync_in.assert_not_called()
        self.assert_all_closed()

    def test_offline_write_does_not_verify(self):
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv(146520000),
             "--confirm", "--backup", os.path.join(self.tempdir, 'b.img')])
        data = args.func(args)
        self.assertEqual(data["written"], 1)
        self.assertEqual(data["verify"]["status"], "skipped")
        self.assertEqual(self.pipes, [])
        self.sync_in.assert_not_called()

    def test_dry_run_has_no_verify(self):
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv(146520000),
             "--radio", MODEL, "--port", "loop://"])
        data = args.func(args)
        self.assertNotIn("verify", data)
        self.assertEqual(self.pipes, [])


class TestCompare(base.BaseTest):
    def test_fields_missing_from_driver_are_skipped(self):
        a = directory.get_radio_by_image(IMG)
        b = directory.get_radio_by_image(IMG)
        real = a.get_memory

        def stripped(n):
            mem = real(n)
            return types.SimpleNamespace(**{
                f: getattr(mem, f) for f in verify_service.FIELDS
                if f != "power"})
        a.get_memory = stripped
        self.assertEqual(verify_service.compare_slot(a, b, 0), [])

    def test_empty_difference_reported(self):
        a = directory.get_radio_by_image(IMG)
        b = directory.get_radio_by_image(IMG)
        mem = b.get_memory(0)
        mem.empty = True
        b.set_memory(mem)
        out = verify_service.compare_slot(a, b, 0)
        self.assertEqual([m["field"] for m in out], ["empty"])


class TestUploadVerify(VerifyBase):
    def upload(self, *extra):
        args = self.parser.parse_args(
            ["--json", "upload", "--radio", MODEL, "--port", "loop://",
             "-i", self.img, "--confirm", *extra])
        return args.func(args)

    def test_upload_verify_ok_compares_all_slots(self):
        data = self.upload()
        self.assertTrue(data["uploaded"])
        self.assertEqual(data["verify"]["status"], "ok")
        self.assertEqual(data["verify"]["checked"], 128)
        self.assert_all_closed()

    def test_upload_mismatch_exit_4(self):
        def tamper(radio):
            mem = radio.get_memory(3)
            mem.freq = 147000000
            mem.empty = False
            radio.set_memory(mem)
        self.tamper = tamper
        with self.assertRaises(CliError) as cm:
            self.upload()
        self.assertEqual(cm.exception.exit_code, EXIT_HARDWARE)
        self.assertTrue(any(d.get("slot") == 3 for d in cm.exception.details))
        self.assert_all_closed()

    def test_upload_unreadable_exit_0(self):
        self.open_error_on = 2
        data = self.upload()
        self.assertEqual(data["verify"]["status"], "unreadable")
        self.assertIn("warning", data)
        self.assert_all_closed()

    def test_upload_no_verify(self):
        data = self.upload("--no-verify")
        self.assertEqual(data["verify"]["status"], "skipped")
        self.sync_in.assert_not_called()
        self.assertEqual(len(self.pipes), 1)


class TestBootscreenVerify(base.BaseTest):
    def test_bootscreen_reports_skipped_with_reason(self):
        from chirp.cli.commands import bootscreen
        from chirp.drivers import baofeng_uv17Pro
        from tests.unit.test_cli_bootscreen import _make_bmp
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        bmp = os.path.join(tmp, 'x.bmp')
        with open(bmp, 'wb') as f:
            f.write(_make_bmp(300, 200))
        args = app.build_parser().parse_args(
            ["--json", "bootscreen", "upload", "--radio", "Baofeng_5RM",
             "--port", "loop://", "--image", bmp, "--confirm"])
        pipe = mock.MagicMock()
        with mock.patch.object(bootscreen.radio_io, "open_serial",
                               return_value=pipe), \
                mock.patch.object(baofeng_uv17Pro, "_upload_boot_screen"):
            data = args.func(args)
        self.assertTrue(data["uploaded"])
        self.assertEqual(data["verify"], {
            "status": "skipped", "checked": 0, "mismatches": [],
            "reason": "radio cannot read back boot screen"})
        pipe.close.assert_called_once()


class TestCompareErrors(VerifyBase):
    def test_unexpected_error_in_compare_is_unreadable(self):
        self.addCleanup(setattr, verify_service, "compare_slot",
                        verify_service.compare_slot)

        def odd(expected, actual, slot):
            raise AttributeError("odd driver attribute")
        verify_service.compare_slot = odd
        data = self.program()
        self.assertEqual(data["written"], 2)
        self.assertEqual(data["verify"]["status"], "unreadable")
        self.assertIn("odd driver attribute", data["verify"]["error"])
        self.assertIn("power-cycle", data["warning"].lower())
        self.assertIn("download", data["warning"])
        self.assert_all_closed()

    def test_error_after_a_mismatch_is_still_a_mismatch(self):
        self.addCleanup(setattr, verify_service, "compare_slot",
                        verify_service.compare_slot)
        calls = []

        def mismatch_then_raise(expected, actual, slot):
            calls.append(slot)
            if len(calls) == 1:
                return [{"slot": slot, "field": "freq",
                         "wrote": 146520000, "read": 146550000}]
            raise AttributeError("odd driver attribute")
        verify_service.compare_slot = mismatch_then_raise
        with self.assertRaises(CliError) as cm:
            self.program()
        err = cm.exception
        self.assertEqual(err.code, "hardware")
        self.assertEqual(err.exit_code, EXIT_HARDWARE)
        mism = [d for d in err.details if "field" in d]
        self.assertEqual([(m["field"], m["read"]) for m in mism],
                         [("freq", 146550000)])
        self.assert_all_closed()


class TestMcpVerify(VerifyBase):
    def setUp(self):
        super().setUp()
        self.tools = tools.Tools(plans.PlanStore())

    def test_write_tools_have_no_skip_parameter(self):
        srv = server.build_server(self.tools)
        raw = asyncio.run(srv.list_tools())
        listed = {t.name: t for t in getattr(raw, "tools", raw)}
        for name in ("program_write", "upload_image"):
            self.assertEqual(
                list(inspect.signature(getattr(tools.Tools, name))
                     .parameters), ["self", "plan_id"])
            props = getattr(
                listed[name], "input_schema", None) or listed[name].inputSchema
            props = props.get("properties", {})
            self.assertEqual(list(props), ["plan_id"])

    def test_program_write_includes_verify(self):
        prop = self.csv(146520000)
        pv = self.tools.program_dry_run(self.img, prop, MODEL, "loop://",
                                        self.tempdir)
        self.assertEqual(pv["status"], "ok", pv)
        d = self.tools.program_write(pv["data"]["plan_id"])
        self.assertEqual(d["status"], "ok", d)
        self.assertEqual(d["data"]["verify"]["status"], "ok")
        self.sync_in.assert_called_once()

    def test_program_write_mismatch_is_error_envelope(self):
        def tamper(radio):
            mem = radio.get_memory(0)
            mem.freq = 147000000
            radio.set_memory(mem)
        self.tamper = tamper
        prop = self.csv(146520000)
        pv = self.tools.program_dry_run(self.img, prop, MODEL, "loop://",
                                        self.tempdir)
        d = self.tools.program_write(pv["data"]["plan_id"])
        self.assertEqual(d["status"], "error")
        self.assertEqual(d["error"]["code"], "hardware")

    def test_upload_image_includes_verify(self):
        dl = os.path.join(self.tempdir, 'dl.img')
        self.sent_ready = False
        self.assertEqual(self.tools.download(MODEL, "loop://", dl)["status"],
                         "ok")
        self.pipes[:] = []
        self.sync_in.reset_mock()
        # Upload an image that differs from the download (the backup).
        radio = directory.get_radio_by_image(self.img)
        mem = radio.get_memory(5)
        mem.empty = False
        mem.freq = 147000000
        radio.set_memory(mem)
        radio.save_mmap(self.img)
        pv = self.tools.upload_image_preview(MODEL, "loop://", self.img, dl)
        self.assertEqual(pv["status"], "ok", pv)
        d = self.tools.upload_image(pv["data"]["plan_id"])
        self.assertEqual(d["status"], "ok", d)
        self.assertEqual(d["data"]["verify"]["status"], "ok")
        self.assertEqual(d["data"]["verify"]["checked"], 128)

    def test_upload_image_mismatch_is_error_envelope_with_backup(self):
        dl = os.path.join(self.tempdir, 'dl.img')
        self.assertEqual(self.tools.download(MODEL, "loop://", dl)["status"],
                         "ok")
        radio = directory.get_radio_by_image(self.img)
        mem = radio.get_memory(5)
        mem.empty = False
        mem.freq = 147000000
        radio.set_memory(mem)
        radio.save_mmap(self.img)

        def tamper(r):
            m = r.get_memory(5)
            m.freq = 148000000
            r.set_memory(m)
        self.tamper = tamper
        pv = self.tools.upload_image_preview(MODEL, "loop://", self.img, dl)
        self.assertEqual(pv["status"], "ok", pv)
        d = self.tools.upload_image(pv["data"]["plan_id"])
        self.assertEqual(d["status"], "error")
        self.assertTrue(server._as_result(d).is_error)
        self.assertEqual(d["error"]["code"], "hardware")
        details = d["error"]["details"]
        self.assertEqual(details[0]["backup"], os.path.realpath(dl))
        self.assertTrue(any(x.get("slot") == 5 and x.get("field") == "freq"
                            for x in details))
