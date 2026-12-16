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

"""The warble bird as ASCII art, for people at a terminal.

One copy of the art lives here; ``warble banner``, ``warble --version`` and
``warble`` with no command all print it. It never appears in ``--json``
output, and color is only used on a real terminal that allows it.
"""

import os

# The art and a same-shaped mask that names each character's color:
# b body, w wing and tail, k beak, e eye, a antenna and feet, t teal
# (antenna tip and radio waves). A space in the mask means no color.
_ART = (
    r"             o",
    r"            /",
    r"        .-'''''-.",
    r"      .'     (o) '.     \   \   \ ",
    r"     /             >     )   )   )",
    r"    |   (`---._   /     /   /   /",
    r"  _/ \   `-----' /",
    r"  \__/'-._____.-'",
    r"         |  |",
)
_MASK = (
    r"             t",
    r"            a",
    r"        bbbbbbbbb",
    r"      bb     eee bb     t   t   t ",
    r"     b             k     t   t   t",
    r"    b   wwwwwww   b     t   t   t",
    r"  ww b   wwwwwww b",
    r"  wwwwbbbbbbbbbbb",
    r"         a  a",
)

# 256-color codes matched to the logo: amber, dark amber, orange, teal, gray.
_COLORS = {"b": 214, "w": 172, "k": 202, "e": None, "a": 245, "t": 43}
_RESET = "\033[0m"


def art(color=False):
    """Return the bird as text, with ANSI colors when ``color`` is true."""
    if not color:
        return "\n".join(line.rstrip() for line in _ART)
    return "\n".join(_paint(line, mask) for line, mask in zip(_ART, _MASK))


def _paint(line, mask):
    out = []
    current = None
    line = line.rstrip()
    for ch, key in zip(line, mask.ljust(len(line))):
        code = _COLORS.get(key)
        if ch == " ":
            code = current     # don't switch colors on whitespace
        if code != current:
            out.append(_RESET if code is None else "\033[38;5;%dm" % code)
            current = code
        out.append(ch)
    if current is not None:
        out.append(_RESET)
    return "".join(out)


def is_terminal(stream):
    """True when ``stream`` is an interactive terminal."""
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


def use_color(stream):
    """Color only on a terminal, and never under NO_COLOR or TERM=dumb."""
    return (is_terminal(stream)
            and not os.environ.get("NO_COLOR")
            and os.environ.get("TERM") != "dumb")
