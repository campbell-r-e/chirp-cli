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
from contextlib import redirect_stdout, redirect_stderr

from tests.unit import base
from chirp.cli import output


class TestEmitter(base.BaseTest):
    def _ok_json(self, data):
        emit = output.Emitter("cmd.sub", as_json=True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = emit.ok(data)
        return rc, json.loads(buf.getvalue())

    def test_ok_envelope_shape(self):
        rc, obj = self._ok_json({"count": 3})
        self.assertEqual(rc, output.EXIT_OK)
        self.assertEqual(obj["status"], "ok")
        self.assertEqual(obj["command"], "cmd.sub")
        self.assertEqual(obj["data"], {"count": 3})

    def test_ok_empty_data_is_object(self):
        _, obj = self._ok_json(None)
        self.assertEqual(obj["data"], {})

    def test_error_envelope_shape(self):
        emit = output.Emitter("program", as_json=True)
        err = output.CliError("boom", code="validation",
                              exit_code=output.EXIT_VALIDATION,
                              details=[{"number": 5, "reason": "bad"}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = emit.fail(err)
        obj = json.loads(buf.getvalue())
        self.assertEqual(rc, output.EXIT_VALIDATION)
        self.assertEqual(obj["status"], "error")
        self.assertEqual(obj["command"], "program")
        self.assertEqual(obj["error"]["code"], "validation")
        self.assertEqual(obj["error"]["message"], "boom")
        self.assertEqual(obj["error"]["details"][0]["number"], 5)

    def test_exit_codes_are_stable(self):
        # The skill branches on these; they must not drift.
        self.assertEqual(
            (output.EXIT_OK, output.EXIT_USAGE, output.EXIT_VALIDATION,
             output.EXIT_HARDWARE, output.EXIT_NETWORK, output.EXIT_NOTFOUND),
            (0, 2, 3, 4, 5, 6))

    def test_clierror_defaults(self):
        err = output.CliError("nope")
        self.assertEqual(err.code, "error")
        self.assertEqual(err.exit_code, 1)
        self.assertEqual(err.details, [])

    def test_human_error_goes_to_stderr(self):
        emit = output.Emitter("radios.detect", as_json=False)
        err = output.CliError("unknown model 'X'",
                              code="not_found",
                              exit_code=output.EXIT_NOTFOUND)
        out, errbuf = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(errbuf):
            rc = emit.fail(err)
        self.assertEqual(rc, output.EXIT_NOTFOUND)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("unknown model 'X'", errbuf.getvalue())

    def test_human_ok_prints_default_rendering(self):
        emit = output.Emitter("radios.list", as_json=False)
        buf = io.StringIO()
        with redirect_stdout(buf):
            emit.ok({"count": 1})
        self.assertEqual(json.loads(buf.getvalue()), {"count": 1})

    def test_human_ok_prints_warning_to_stderr(self):
        emit = output.Emitter("program", as_json=False)
        out, errbuf = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(errbuf):
            emit.ok({"written": 1, "warning": "could not read back"})
        self.assertEqual(errbuf.getvalue(),
                         "warning: could not read back\n")

    def test_json_ok_leaves_stderr_alone(self):
        emit = output.Emitter("program", as_json=True)
        out, errbuf = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(errbuf):
            emit.ok({"warning": "could not read back"})
        self.assertEqual(errbuf.getvalue(), "")
        self.assertEqual(json.loads(out.getvalue())["data"]["warning"],
                         "could not read back")

    def test_every_code_maps_to_its_documented_exit_code(self):
        expected = {"usage": 2, "validation": 3, "hardware": 4,
                    "network": 5, "not_found": 6, "internal": 1,
                    "error": 1, "interrupted": 1}
        for code, exit_code in expected.items():
            self.assertEqual(output.CliError("x", code=code).exit_code,
                             exit_code, code)

    def test_explicit_exit_code_still_wins(self):
        self.assertEqual(
            output.CliError("x", code="usage", exit_code=9).exit_code, 9)

    def test_service_error_codes_all_map(self):
        from chirp.services import errors as service_errors
        for cls in (service_errors.UsageError, service_errors.ValidationError,
                    service_errors.HardwareError, service_errors.NetworkError,
                    service_errors.NotFoundError,
                    service_errors.InternalError):
            err = output.cli_error(cls("m"))
            self.assertEqual(err.exit_code, output._CODE_TO_EXIT.get(
                cls.code, 1))
            self.assertEqual(err.code, cls.code)
