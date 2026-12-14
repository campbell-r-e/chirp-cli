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

"""The warble skill has one canonical copy; .claude/skills/ links to it."""

import os

from tests.unit import base

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


class TestSkillLayout(base.BaseTest):
    def test_claude_skill_is_symlink_to_canonical_copy(self):
        link = os.path.join(ROOT, '.claude', 'skills', 'warble')
        if os.name == 'nt' and os.path.isfile(link):
            # git checks symlinks out as small text files unless
            # core.symlinks is enabled (Windows developer mode).
            with open(link) as f:
                self.assertEqual(f.read().strip(), '../../skills/warble')
            return
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link),
                         os.path.realpath(os.path.join(ROOT, 'skills',
                                                       'warble')))
        self.assertTrue(os.path.exists(os.path.join(link, 'SKILL.md')))
