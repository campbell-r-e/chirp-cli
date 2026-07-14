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

"""Headless application/service layer for CHIRP.

Each module here exposes UI-agnostic *operations* -- plain arguments in, plain
data (or driver objects) out -- with no argparse, no wx, and no printing. Both
the ``chirpcli`` CLI and the wxPython GUI call into this layer so the two
frontends share one implementation of the risky bits (querying sources,
merging/validating channels, diffing and writing radios). Errors are raised as
:class:`chirp.services.errors.ServiceError` subclasses; each frontend maps
those onto its own contract (CLI exit codes, GUI message boxes).
"""
