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

import io
import json
import os
import shutil
import tempfile
from unittest import mock

from tests.unit import base
from chirp import chirp_common, directory
from chirp.cli import app
from chirp.cli.commands import program
from chirp.services import program as program_service
from chirp.cli.output import CliError, EXIT_VALIDATION, EXIT_USAGE

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class TestCliProgram(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)

    def _proposed(self, *freqs):
        from chirp.drivers import generic_csv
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

    def _recording_dst(self):
        """A real loaded UV-5R radio with write ops replaced by recorders."""
        dst = directory.get_radio_by_image(self.img)
        self.calls = []
        dst.set_memory = lambda *a, **k: self.calls.append('set_memory')
        dst.sync_out = lambda *a, **k: self.calls.append('sync_out')
        dst.sync_in = lambda *a, **k: self.calls.append('sync_in')
        dst.save_mmap = lambda *a, **k: self.calls.append('save_mmap')
        return dst

    def _run(self, argv, dst):
        args = self.parser.parse_args(["--json", "program", *argv])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst):
            return args.func(args)

    # ---- invariant 1: no --confirm => nothing is written ----------------
    def test_dry_run_never_writes(self):
        dst = self._recording_dst()
        data = self._run([self.img, self._proposed(146520000, 446000000)],
                         dst)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["would_write"], 2)
        self.assertNotIn('set_memory', self.calls)
        self.assertNotIn('sync_out', self.calls)
        self.assertNotIn('save_mmap', self.calls)

    # ---- invariant 2: incompatible channel => abort, nothing written ----
    def test_incompatible_aborts_before_write(self):
        dst = self._recording_dst()
        # 902 MHz is out of the UV-5R's supported ranges.
        proposed = self._proposed(146520000, 902500000)
        with self.assertRaises(CliError) as cm:
            self._run([self.img, proposed, "--confirm"], dst)
        self.assertEqual(cm.exception.exit_code, EXIT_VALIDATION)
        self.assertNotIn('set_memory', self.calls)
        self.assertNotIn('save_mmap', self.calls)
        detail_nums = [d["number"] for d in cm.exception.details]
        self.assertIn(1, detail_nums)

    # ---- invariant 3: confirm => backup happens before the first write --
    def test_confirm_backs_up_before_writing(self):
        dst = self._recording_dst()
        bkp = os.path.join(self.tempdir, 'backup.img')
        data = self._run(
            [self.img, self._proposed(146520000, 446000000),
             "--confirm", "--backup", bkp], dst)
        self.assertEqual(data["written"], 2)
        self.assertEqual(data["backup"], bkp)
        # The first save_mmap (the backup) must precede any set_memory.
        self.assertIn('save_mmap', self.calls)
        self.assertIn('set_memory', self.calls)
        self.assertLess(self.calls.index('save_mmap'),
                        self.calls.index('set_memory'))

    def test_no_backup_skips_backup(self):
        dst = self._recording_dst()
        data = self._run(
            [self.img, self._proposed(146520000),
             "--confirm", "--no-backup"], dst)
        self.assertIsNone(data["backup"])
        self.assertIn('set_memory', self.calls)

    # ---- hardware write path (--port) -----------------------------------
    def _run_hw(self, argv, dst):
        args = self.parser.parse_args(["--json", "program", *argv])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst), \
             mock.patch.object(program.radio_io, 'open_serial',
                               return_value=mock.MagicMock(name='serial')):
            return args.func(args)

    # ---- invariant 4: a hardware write must NOT read the radio first -----
    def test_hardware_write_uploads_without_reading_first(self):
        # These clone-mode Baofengs choke ("Unexpected response from radio")
        # if a download is immediately followed by an upload in one session.
        # The write must be sourced from the provided image: no sync_in, one
        # sync_out, with the port attached only for the write.
        dst = self._recording_dst()
        dst.set_pipe = lambda *a, **k: self.calls.append('set_pipe')
        data = self._run_hw(
            [self.img, self._proposed(146520000, 446000000),
             "--radio", MODEL, "--port", "/dev/null", "--confirm",
             "--no-verify",
             "--backup", os.path.join(self.tempdir, 'b.img')], dst)
        self.assertEqual(data["written"], 2)
        self.assertNotIn('sync_in', self.calls)
        self.assertIn('sync_out', self.calls)
        # Port attached (set_pipe) before the upload (sync_out).
        self.assertIn('set_pipe', self.calls)
        self.assertLess(self.calls.index('set_pipe'),
                        self.calls.index('sync_out'))

    # ---- invariant 5: wrong-model base image is refused, not written -----
    def test_hardware_rejects_mismatched_image_model(self):
        dst = self._recording_dst()   # a Baofeng_UV-5R image
        with self.assertRaises(CliError) as cm:
            self._run_hw(
                [self.img, self._proposed(146520000),
                 "--radio", "Baofeng_5RM", "--port", "/dev/null",
                 "--confirm"], dst)
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        self.assertNotIn('sync_out', self.calls)

    # ---- audit fixes ------------------------------------------------------
    def _run_real(self, argv, **kw):
        """Run program on the real image (no mocks of the radio)."""
        args = self.parser.parse_args(["--json", "program", *argv])
        return args.func(args)

    def test_default_backup_name_is_unique_and_never_overwritten(self):
        prop = self._proposed(146520000)
        os.chdir(self.tempdir)
        self.addCleanup(os.chdir, os.getcwd())
        t1 = mock.patch.object(program.radio_io, 'backup_timestamp',
                               return_value='2026-12-14T100000Z')
        t2 = mock.patch.object(program.radio_io, 'backup_timestamp',
                               return_value='2026-12-14T100001Z')
        with t1:
            d1 = self._run_real([self.img, prop, "--confirm"])
        self.assertNotIn("now", d1["backup"])
        self.assertEqual(d1["backup_source"], "input_image")
        with open(d1["backup"], 'rb') as f:
            first = f.read()
        with t2:
            d2 = self._run_real([self.img, prop, "--confirm"])
        self.assertNotEqual(d1["backup"], d2["backup"])
        with open(d1["backup"], 'rb') as f:
            self.assertEqual(f.read(), first)
        # Same second again: the existing file must be refused, not replaced.
        with t2:
            with self.assertRaises(CliError) as cm:
                self._run_real([self.img, prop, "--confirm"])
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)

    def test_default_when_is_real_utc_time(self):
        stamp = program.radio_io.backup_timestamp()
        self.assertRegex(stamp, r'^\d{4}-\d\d-\d\dT\d{6}Z$')

    def test_existing_explicit_backup_refused_before_write(self):
        dst = self._recording_dst()
        bkp = os.path.join(self.tempdir, 'exists.img')
        with open(bkp, 'wb') as f:
            f.write(b'keep me')
        with self.assertRaises(CliError) as cm:
            self._run([self.img, self._proposed(146520000), "--confirm",
                       "--backup", bkp], dst)
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        self.assertNotIn('set_memory', self.calls)
        with open(bkp, 'rb') as f:
            self.assertEqual(f.read(), b'keep me')

    def test_hardware_backup_is_labeled_input_image(self):
        dst = self._recording_dst()
        dst.set_pipe = lambda *a, **k: None
        data = self._run_hw(
            [self.img, self._proposed(146520000), "--radio", MODEL,
             "--port", "/dev/null", "--confirm", "--no-verify",
             "--backup", os.path.join(self.tempdir, 'b.img')], dst)
        self.assertEqual(data["backup_source"], "input_image")
        self.assertIn("not a fresh read", data["backup_note"])

    def test_diff_reports_unreadable_slots_separately(self):
        dst = self._recording_dst()
        real = dst.get_memory

        def flaky(n):
            if n == 1:
                raise IndexError(n)
            return real(n)
        dst.get_memory = flaky
        plan = []
        for n in (0, 1):
            m = chirp_common.Memory()
            m.number = n
            m.freq = 146520000
            plan.append(m)
        diff = program_service.diff_plan(dst, plan)
        self.assertEqual(diff["unreadable"], [1])
        self.assertNotIn(1, diff["added"])

    def test_diff_does_not_swallow_unexpected_errors(self):
        dst = self._recording_dst()
        dst.get_memory = mock.Mock(side_effect=RuntimeError("driver bug"))
        m = chirp_common.Memory()
        m.number = 0
        with self.assertRaises(RuntimeError):
            program_service.diff_plan(dst, [m])

    def test_non_clone_radio_with_port_is_refused(self):
        dst = self._recording_dst()
        with mock.patch.object(program.radio_io, 'resolve_radio_class',
                               return_value=chirp_common.FileBackedRadio):
            with self.assertRaises(CliError) as cm:
                self._run_hw([self.img, self._proposed(146520000),
                              "--radio", MODEL, "--port", "/dev/null",
                              "--confirm"], dst)
        self.assertEqual(cm.exception.code, "hardware")
        self.assertNotIn('set_memory', self.calls)

    def test_write_failure_reports_backup_and_closes_port(self):
        dst = self._recording_dst()
        dst.set_pipe = lambda *a, **k: None
        dst.sync_out = mock.Mock(side_effect=RuntimeError("link dropped"))
        pipe = mock.MagicMock(name='serial')
        bkp = os.path.join(self.tempdir, 'b.img')
        args = self.parser.parse_args(
            ["--json", "program", self.img, self._proposed(146520000),
             "--radio", MODEL, "--port", "/dev/null", "--confirm",
             "--backup", bkp])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst), \
             mock.patch.object(program.radio_io, 'open_serial',
                               return_value=pipe):
            with self.assertRaises(CliError) as cm:
                args.func(args)
        self.assertEqual(cm.exception.details[0]["backup"], bkp)
        pipe.close.assert_called_once()

    def test_offline_confirm_saves_image_atomically(self):
        prop = self._proposed(146520000)
        data = self._run_real([self.img, prop, "--confirm", "--backup",
                               os.path.join(self.tempdir, 'b.img')])
        self.assertEqual(data["written"], 1)
        mem = directory.get_radio_by_image(self.img).get_memory(0)
        self.assertEqual(mem.freq, 146520000)
        self.assertEqual(
            [f for f in os.listdir(self.tempdir) if f.endswith('.tmp')], [])


class TestMainRendering(base.BaseTest):
    def test_render_failure_after_success_is_not_a_command_failure(self):
        from chirp.cli.commands import radios
        with mock.patch.object(app.output.Emitter, 'ok',
                               side_effect=ValueError("cannot render")), \
             mock.patch.object(radios, 'cmd_list', create=True):
            parser = app.build_parser()
            args = parser.parse_args(["--json", "radios", "list"])
            handler = mock.Mock(return_value={"x": 1})
            args.func = handler
            with mock.patch.object(app, 'build_parser') as bp, \
                    mock.patch('sys.stdout', new_callable=io.StringIO) as out:
                bp.return_value.parse_args.return_value = args
                rc = app.main(["--json", "radios", "list"])
        handler.assert_called_once()
        self.assertEqual(rc, 0)
        envelope = json.loads(out.getvalue())
        self.assertEqual(envelope["status"], "ok")
        self.assertEqual(envelope["data"], {})
        self.assertIn("cannot render", envelope["render_error"])


class TestNoRestoreAck(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)
        from chirp.drivers import generic_csv
        radio = generic_csv.CSVRadio(None)
        radio.clear()
        m = chirp_common.Memory()
        m.number = 0
        m.empty = False
        m.freq = 146520000
        radio.set_memory(m)
        self.csv = os.path.join(self.tempdir, 'p.csv')
        radio.save(self.csv)

    def _hw(self, *extra):
        dst = directory.get_radio_by_image(self.img)
        self.calls = []
        dst.set_memory = lambda *a, **k: self.calls.append('set_memory')
        dst.sync_out = lambda *a, **k: self.calls.append('sync_out')
        dst.set_pipe = lambda *a, **k: None
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv, "--radio", MODEL,
             "--port", "/dev/null", "--confirm", "--no-backup",
             "--no-verify", *extra])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst), \
             mock.patch.object(program.radio_io, 'open_serial',
                               return_value=mock.MagicMock()):
            return args.func(args)

    def test_hardware_no_backup_refused_without_ack(self):
        with self.assertRaises(CliError) as cm:
            self._hw()
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        self.assertEqual(cm.exception.code, "usage")
        self.assertIn("no restore point", cm.exception.message)
        self.assertEqual(self.calls, [])

    def test_hardware_no_backup_allowed_with_ack(self):
        data = self._hw("--i-understand-no-restore")
        self.assertEqual(data["written"], 1)
        self.assertIsNone(data["backup"])
        self.assertIn('sync_out', self.calls)

    def test_offline_no_backup_needs_no_ack(self):
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv, "--confirm",
             "--no-backup"])
        self.assertEqual(args.func(args)["written"], 1)

    def test_hardware_dry_run_no_backup_not_refused(self):
        dst = directory.get_radio_by_image(self.img)
        args = self.parser.parse_args(
            ["--json", "program", self.img, self.csv, "--radio", MODEL,
             "--port", "/dev/null", "--no-backup"])
        with mock.patch.object(program.radio_io, 'radio_from_image',
                               return_value=dst):
            self.assertTrue(args.func(args)["dry_run"])
