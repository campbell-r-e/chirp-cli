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

import subprocess
import sys
import unittest


class TestAppImportIsPure(unittest.TestCase):
    def test_import_does_not_touch_environment_or_builtins(self):
        code = (
            "import builtins, os; os.environ.pop('CHIRP_TESTENV', None)\n"
            "import chirp.cli.app as app\n"
            "assert 'CHIRP_TESTENV' not in os.environ\n"
            "assert not hasattr(builtins, '_')\n"
            "assert 'chirp.directory' not in __import__('sys').modules\n"
            "app.build_parser()\n"
            "assert os.environ['CHIRP_TESTENV'] == '1'\n"
            "assert callable(builtins._)\n")
        r = subprocess.run([sys.executable, "-I", "-c", code],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
