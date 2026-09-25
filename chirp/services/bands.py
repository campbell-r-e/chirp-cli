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

"""Friendly amateur/GMRS band names -> (lo_hz, hi_hz) tuples.

RepeaterBook's ``bands`` param is a list of ``(lo, hi)`` Hz tuples. The
now-removed GUI derived these from ``bandplan.BandPlans``; this small static
map keeps the headless service (and the CLI on top of it) dependency-light.
Revisit if we ever need full band-plan fidelity.
"""

from chirp.services.errors import UsageError

BANDS = {
    "10m":   (28_000_000,    29_700_000),
    "6m":    (50_000_000,    54_000_000),
    "2m":    (144_000_000,   148_000_000),
    "1.25m": (222_000_000,   225_000_000),
    "70cm":  (420_000_000,   450_000_000),
    "33cm":  (902_000_000,   928_000_000),
    "23cm":  (1_240_000_000, 1_300_000_000),
    "gmrs":  (462_000_000,   468_000_000),
}


def parse_bands(spec):
    """Parse a comma-separated band spec ("2m,70cm") into (lo, hi) tuples.

    :raises chirp.services.errors.UsageError: on an unknown band name.
    """
    if not spec:
        return []
    out = []
    for name in (s.strip().lower() for s in spec.split(",") if s.strip()):
        if name not in BANDS:
            raise UsageError(
                "unknown band %r (known: %s)" % (name, ", ".join(BANDS)))
        out.append(BANDS[name])
    return out
