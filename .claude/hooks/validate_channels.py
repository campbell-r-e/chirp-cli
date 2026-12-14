#!/usr/bin/env python
#
#  validate_channels.py - Sanity-check a channel CSV before it can
#                         reach a radio.
#
# Copyright 2026  Campbell Reed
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

"""Coarse sanity check of a native channel CSV, run when a CSV is written.

This is NOT a legality or per-radio check. It compares frequencies against a
coarse, static map of common amateur and GMRS bands (chirp.services.bands)
and checks a few obvious data-entry mistakes. A file that passes here can
still contain a frequency a given radio cannot or must not transmit on, and
a file that fails may be fine for some radios. The per-radio authority is
`warble channels validate --for MODEL` and the safety gate in `warble
program`; always rely on those before writing to a radio.

Checks (all coarse):

  * transmit frequency outside every band in the coarse map -- receive can
    be inside while rx+offset lands outside
  * receive frequency outside every band in the coarse map
  * duplex/offset disagreement (shift direction set, offset zero)
  * CTCSS tone or DTCS code the hardware cannot represent
  * unknown emission mode
  * duplicate location numbers (later row silently wins)
  * channel name longer than most radios display

Exits non-zero if any ERROR fired. WARNs are printed but do not fail.
"""

import os
import sys

# Run from the repo root so `chirp` imports resolve without installation.
sys.path.insert(0, os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', '..')))

from chirp import chirp_common                              # noqa: E402
from chirp.drivers import generic_csv                       # noqa: E402
from chirp.services.bands import BANDS                      # noqa: E402

# Most radios show 6-8 characters; longer names get truncated silently.
NAME_LIMIT = 8


def in_any_band(hz):
    return any(lo <= hz <= hi for lo, hi in BANDS.values())


def band_name(hz):
    for name, (lo, hi) in BANDS.items():
        if lo <= hz <= hi:
            return name
    return None


def tx_freq(mem):
    """Where this memory will actually transmit, or None if it cannot."""
    if mem.duplex == 'off':
        return None
    if mem.duplex == 'split':
        return mem.offset
    if mem.duplex == '+':
        return mem.freq + mem.offset
    if mem.duplex == '-':
        return mem.freq - mem.offset
    return mem.freq


def check(mem, seen, errors, warnings):
    where = 'row %s (%s)' % (mem.number, mem.name or 'unnamed')

    if mem.number in seen:
        errors.append('%s: duplicate location %s -- the later row silently '
                      'overwrites the earlier one' % (where, mem.number))
    seen.add(mem.number)

    if not in_any_band(mem.freq):
        errors.append('%s: receive frequency %.5f MHz is not in any known '
                      'band' % (where, mem.freq / 1e6))

    tx = tx_freq(mem)
    if tx is not None:
        if not in_any_band(tx):
            errors.append(
                '%s: TRANSMIT frequency %.5f MHz (rx %.5f duplex %r offset '
                '%.5f) is not in any known band'
                % (where, tx / 1e6, mem.freq / 1e6, mem.duplex,
                   mem.offset / 1e6))
        elif in_any_band(mem.freq) and band_name(tx) != band_name(mem.freq):
            errors.append(
                '%s: transmits in %s but receives in %s -- offset almost '
                'certainly wrong'
                % (where, band_name(tx), band_name(mem.freq)))

    if mem.duplex in ('+', '-') and mem.offset == 0:
        errors.append('%s: duplex %r with a zero offset -- shift direction '
                      'set but no shift' % (where, mem.duplex))

    if mem.tmode in ('Tone', 'TSQL', 'Cross'):
        for label, tone in (('rtone', mem.rtone), ('ctone', mem.ctone)):
            if tone not in chirp_common.TONES:
                errors.append('%s: %s %s Hz is not a standard CTCSS tone'
                              % (where, label, tone))

    if mem.tmode in ('DTCS', 'DTCS-R', 'Cross'):
        if mem.dtcs not in chirp_common.DTCS_CODES:
            errors.append('%s: DTCS code %s is not a standard code'
                          % (where, mem.dtcs))

    if mem.mode not in chirp_common.MODES:
        errors.append('%s: unknown mode %r (known: %s)'
                      % (where, mem.mode, ', '.join(chirp_common.MODES)))

    if len(mem.name) > NAME_LIMIT:
        warnings.append('%s: name %r is %d characters; most radios truncate '
                        'past %d' % (where, mem.name, len(mem.name),
                                     NAME_LIMIT))


def is_native_channel_csv(path):
    """Is this a native channel list, or just some other CSV?

    The tree carries CSVs this validator has no business judging -- the
    RT-format driver fixtures in tests/unit/, for one. Deciding that from the
    header keeps a genuinely corrupt channel list an error while leaving
    everything else alone.
    """
    try:
        with open(path, 'r') as f:
            header = f.readline()
    except OSError:
        return False
    fields = {h.strip() for h in header.split(',')}
    return {'Location', 'Frequency'}.issubset(fields)


def main(path):
    if not is_native_channel_csv(path):
        return 0

    try:
        radio = generic_csv.CSVRadio(path)
    except Exception as e:
        print('%s: looks like a channel CSV but could not be parsed: %s'
              % (path, e))
        return 1

    errors = list(getattr(radio, 'errors', []) or [])
    warnings = []
    seen = set()

    populated = [m for m in radio.memories if not m.empty]
    if not populated:
        # Not a channel CSV at all (some other CSV in the tree) -- and an
        # empty channel list is the CLI's problem, not this hook's.
        return 0

    for mem in populated:
        check(mem, seen, errors, warnings)

    for w in warnings:
        print('WARN  %s' % w)
    for e in errors:
        print('ERROR %s' % e)

    if errors:
        print('\n%d channel(s) checked, %d error(s). This file is not safe '
              'to program.' % (len(populated), len(errors)))
        return 1
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('usage: validate_channels.py <file.csv>')
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
