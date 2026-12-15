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

"""Tests for ``warble upload`` and ``warble download`` (no hardware)."""

import os
import shutil
import tempfile
from unittest import mock

from tests.unit import base
from chirp import directory
from chirp.cli import app, radio_io
from chirp.cli.commands import upload
from chirp.cli.output import CliError, EXIT_USAGE, EXIT_HARDWARE

IMG = os.path.join(os.path.dirname(__file__), '..', 'images',
                   'Baofeng_UV-5R.img')
MODEL = "Baofeng_UV-5R"


class _FakePipe:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class TestUpload(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.parser = app.build_parser()
        self.img = os.path.join(self.tempdir, 'cur.img')
        shutil.copy(IMG, self.img)
        self.pipe = _FakePipe()
        self.open_serial = mock.patch.object(
            upload.radio_io, 'open_serial', return_value=self.pipe).start()
        self.addCleanup(mock.patch.stopall)
        self.sync_out = mock.patch.object(
            directory.get_radio(MODEL), 'sync_out').start()

    def _run(self, *argv):
        args = self.parser.parse_args(["--json", "upload", *argv])
        return args.func(args)

    def test_dry_run_touches_no_serial_and_no_sync_out(self):
        data = self._run("--radio", MODEL, "--port", "loop://",
                         "-i", self.img)
        self.assertTrue(data["dry_run"])
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_confirm_syncs_out_once_and_closes_port(self):
        data = self._run("--radio", MODEL, "--port", "loop://",
                         "-i", self.img, "--confirm", "--no-verify")
        self.assertTrue(data["uploaded"])
        self.open_serial.assert_called_once()
        self.sync_out.assert_called_once()
        self.assertTrue(self.pipe.closed)

    def test_mismatched_image_refused_before_port_opened(self):
        with self.assertRaises(CliError) as cm:
            self._run("--radio", "Baofeng_5RM", "--port", "loop://",
                      "-i", self.img, "--confirm")
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        self.open_serial.assert_not_called()
        self.sync_out.assert_not_called()

    def test_garbage_image_refused_before_port_opened(self):
        bad = os.path.join(self.tempdir, 'bad.img')
        with open(bad, 'wb') as f:
            f.write(b'not a radio image')
        with self.assertRaises(CliError) as cm:
            self._run("--radio", MODEL, "--port", "loop://",
                      "-i", bad, "--confirm")
        self.assertEqual(cm.exception.code, "usage")
        self.open_serial.assert_not_called()

    def test_port_closed_when_upload_fails(self):
        self.sync_out.side_effect = RuntimeError("boom")
        with self.assertRaises(CliError) as cm:
            self._run("--radio", MODEL, "--port", "loop://",
                      "-i", self.img, "--confirm")
        self.assertEqual(cm.exception.exit_code, EXIT_HARDWARE)
        self.assertTrue(self.pipe.closed)


class TestDownload(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.parser = app.build_parser()
        self.pipe = _FakePipe()
        mock.patch.object(radio_io, 'open_serial',
                          return_value=self.pipe).start()
        self.addCleanup(mock.patch.stopall)
        rclass = directory.get_radio(MODEL)

        def fake_sync_in(radio):
            radio.load_mmap(IMG)
        mock.patch.object(rclass, 'sync_in', fake_sync_in).start()

    def _run(self, out):
        args = self.parser.parse_args(
            ["--json", "download", "--radio", MODEL, "--port", "loop://",
             "-o", out])
        return args.func(args)

    def test_download_writes_image_and_closes_port(self):
        out = os.path.join(self.tempdir, 'new.img')
        data = self._run(out)
        self.assertEqual(data["output"], out)
        self.assertTrue(os.path.getsize(out) > 0)
        self.assertTrue(self.pipe.closed)

    def test_download_refuses_existing_file(self):
        out = os.path.join(self.tempdir, 'old.img')
        with open(out, 'wb') as f:
            f.write(b'restore point')
        with mock.patch.object(radio_io, 'open_serial') as opener:
            with self.assertRaises(CliError) as cm:
                self._run(out)
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        opener.assert_not_called()
        with open(out, 'rb') as f:
            self.assertEqual(f.read(), b'restore point')


class TestRadioIoHelpers(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        app.build_parser()      # installs the gettext stub the drivers use

    def test_save_image_atomic_failure_leaves_original(self):
        path = os.path.join(self.tempdir, 'a.img')
        with open(path, 'wb') as f:
            f.write(b'original')
        radio = mock.Mock()
        radio.save_mmap.side_effect = IOError("disk full")
        with self.assertRaises(CliError) as cm:
            radio_io.save_image_atomic(radio, path)
        self.assertEqual(cm.exception.exit_code, EXIT_HARDWARE)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'original')
        self.assertEqual(os.listdir(self.tempdir), ['a.img'])

    def test_save_image_atomic_replaces(self):
        path = os.path.join(self.tempdir, 'a.img')
        with open(path, 'wb') as f:
            f.write(b'original')
        radio = mock.Mock()
        radio.save_mmap.side_effect = (
            lambda p: open(p, 'wb').write(b'new'))
        radio_io.save_image_atomic(radio, path)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'new')
        self.assertEqual(os.listdir(self.tempdir), ['a.img'])

    def _writer(self, data):
        radio = mock.Mock()

        def save(p):
            with open(p, 'wb') as f:
                f.write(data)
        radio.save_mmap.side_effect = save
        return radio

    def test_save_image_atomic_writes_through_symlink(self):
        real_dir = os.path.join(self.tempdir, 'real')
        os.mkdir(real_dir)
        real = os.path.join(real_dir, 'a.img')
        with open(real, 'wb') as f:
            f.write(b'original')
        link = os.path.join(self.tempdir, 'link.img')
        os.symlink(real, link)
        radio_io.save_image_atomic(self._writer(b'new'), link)
        self.assertTrue(os.path.islink(link))
        with open(real, 'rb') as f:
            self.assertEqual(f.read(), b'new')
        self.assertEqual(sorted(os.listdir(real_dir)), ['a.img'])

    def test_save_image_atomic_no_overwrite_creates_new_file(self):
        path = os.path.join(self.tempdir, 'backup.img')
        radio_io.save_image_atomic(self._writer(b'snap'), path,
                                   overwrite=False)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'snap')
        self.assertEqual(os.listdir(self.tempdir), ['backup.img'])

    def test_save_image_atomic_no_overwrite_keeps_existing(self):
        # The file can appear after require_new_file was checked; the
        # backup must still never replace it.
        path = os.path.join(self.tempdir, 'backup.img')
        with open(path, 'wb') as f:
            f.write(b'restore point')
        with self.assertRaises(CliError) as cm:
            radio_io.save_image_atomic(self._writer(b'other'), path,
                                       overwrite=False)
        self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'restore point')
        self.assertEqual(os.listdir(self.tempdir), ['backup.img'])

    def test_save_image_atomic_no_overwrite_without_hard_links(self):
        path = os.path.join(self.tempdir, 'backup.img')
        with mock.patch('os.link', side_effect=OSError("no hard links")):
            radio_io.save_image_atomic(self._writer(b'snap'), path,
                                       overwrite=False)
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'snap')
        self.assertEqual(os.listdir(self.tempdir), ['backup.img'])

    def test_garbage_image_and_csv_are_usage_errors(self):
        bad = os.path.join(self.tempdir, 'garbage.img')
        with open(bad, 'wb') as f:
            f.write(b'garbage\x00\x01')
        for fn in (radio_io.radio_from_image, radio_io.radio_from_csv):
            with self.assertRaises(CliError) as cm:
                fn(bad)
            self.assertEqual(cm.exception.code, "usage")
            self.assertEqual(cm.exception.exit_code, EXIT_USAGE)
