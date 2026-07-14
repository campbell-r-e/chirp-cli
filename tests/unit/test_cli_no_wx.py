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

"""Guard: the headless CLI + service layer must not pull in wxPython.

`pip install chirp` (no [gui] extra) ships no wxPython, so the CLI and the
service layer it stands on must import cleanly without it. This is the check
that keeps the GUI dependency from silently creeping back into the headless
path. It runs in a fresh subprocess -- with ``wx`` blocked from importing --
so the result does not depend on whether the dev env happens to have wxPython.
"""

import subprocess
import sys

from tests.unit import base

# Import the headless surfaces, then assert wx never got imported. `wx` is
# poisoned in sys.modules (set to None) so any accidental `import wx` raises.
_PROBE = """
import sys
sys.modules['wx'] = None
import chirp.cli.app
import chirp.cli.main
import chirp.services.query
assert 'wx' not in [m for m in sys.modules if sys.modules[m] is not None], \\
    'wxPython was imported by the headless CLI/service path'
print('ok')
"""


class TestHeadlessImportsNoWx(base.BaseTest):
    def test_cli_and_services_import_without_wx(self):
        proc = subprocess.run([sys.executable, "-c", _PROBE],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0,
                         msg="headless import failed:\n%s" % proc.stderr)
        self.assertIn("ok", proc.stdout)
