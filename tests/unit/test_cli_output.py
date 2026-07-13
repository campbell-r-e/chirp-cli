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

    def test_human_ok_prints_supplied_text(self):
        emit = output.Emitter("radios.list", as_json=False)
        buf = io.StringIO()
        with redirect_stdout(buf):
            emit.ok({"count": 1}, human="1 radio")
        self.assertEqual(buf.getvalue().strip(), "1 radio")
