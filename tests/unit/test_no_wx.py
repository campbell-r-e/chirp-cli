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

"""Guard: this fork is CLI-only and must not import wx anywhere.

The upstream-sync policy in .github/workflows/upstream-build.yml drops the
GUI paths on every merge, but a clean merge that *adds* a file under a path
the denylist does not name would reintroduce wx without any conflict to
notice. This test is the backstop for that: if the policy ever misses
something, the suite says so instead of the GUI quietly coming back.

Source files are parsed with ast rather than imported, so this stays fast and
free of import side effects.
"""

import ast
import os

from tests.unit import base

FORBIDDEN_ROOTS = {'wx', 'chirp.wxui'}

CHIRP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def _forbidden(name):
    """Does this dotted module name name a forbidden root?"""
    if name is None:
        return False
    return any(name == root or name.startswith(root + '.')
               for root in FORBIDDEN_ROOTS)


def _python_files(*subdirs):
    for subdir in subdirs:
        for dirpath, dirnames, filenames in os.walk(
                os.path.join(CHIRP_ROOT, subdir)):
            dirnames[:] = [d for d in dirnames
                           if d not in ('__pycache__', '.tox', 'build')]
            for filename in filenames:
                if filename.endswith('.py'):
                    yield os.path.join(dirpath, filename)


class TestNoWx(base.BaseTest):
    def _offending_imports(self, path):
        with open(path, 'rb') as f:
            source = f.read()
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as e:
            self.fail('%s does not parse: %s' % (path, e))

        offenders = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _forbidden(alias.name):
                        offenders.append((node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom):
                # level > 0 is a relative import, which cannot reach wx.
                if node.level == 0 and _forbidden(node.module):
                    offenders.append((node.lineno, node.module))
        return offenders

    def test_no_wx_imports(self):
        found = []
        for path in _python_files('chirp', 'tests', 'tools'):
            for lineno, name in self._offending_imports(path):
                found.append('%s:%d imports %s'
                             % (os.path.relpath(path, CHIRP_ROOT),
                                lineno, name))
        self.assertEqual(
            [], sorted(found),
            'This fork is CLI-only; wx and chirp.wxui must not be imported. '
            'If an upstream merge reintroduced these, add the paths to '
            '.github/upstream-drop-paths.txt.')

    def test_wxui_package_is_gone(self):
        # Look for source, not for the directory. A developer who had the GUI
        # checked out before this change keeps a stale chirp/wxui/__pycache__
        # until they clean it, and Python will not import from that without
        # the .py alongside it -- failing on it would be a false positive for
        # exactly the person upgrading.
        wxui = os.path.join(CHIRP_ROOT, 'chirp', 'wxui')
        sources = []
        for dirpath, dirnames, filenames in os.walk(wxui):
            dirnames[:] = [d for d in dirnames if d != '__pycache__']
            sources.extend(os.path.join(dirpath, f)
                           for f in filenames if f.endswith('.py'))
        self.assertEqual(
            [], sorted(sources),
            'chirp/wxui/ has source again. An upstream merge probably '
            're-added it; see .github/upstream-drop-paths.txt and '
            'tools/sync-upstream.sh.')

    def test_guard_actually_detects_an_import(self):
        # A guard that silently matches nothing would pass forever. Prove the
        # detector fires on the exact forms it is meant to catch.
        import tempfile
        cases = ['import wx\n',
                 'import wx.lib.scrolledpanel\n',
                 'from wx import Panel\n',
                 'from chirp.wxui import config\n',
                 'import chirp.wxui\n']
        for source in cases:
            with tempfile.NamedTemporaryFile('w', suffix='.py',
                                             delete=False) as f:
                f.write(source)
                name = f.name
            try:
                self.assertTrue(self._offending_imports(name),
                                'guard failed to flag %r' % source)
            finally:
                os.unlink(name)

        with tempfile.NamedTemporaryFile('w', suffix='.py',
                                         delete=False) as f:
            # Near-misses that must NOT trip the guard.
            f.write('import wxyz\nfrom chirp import config\n')
            name = f.name
        try:
            self.assertEqual([], self._offending_imports(name))
        finally:
            os.unlink(name)
