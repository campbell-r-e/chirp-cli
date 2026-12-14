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

"""UI-agnostic exceptions raised by the service layer.

A service operation signals failure by raising a :class:`ServiceError`
subclass. Each subclass carries a stable ``code`` string that a caller
translates onto its own contract -- the CLI maps it to a process exit code
(see :func:`chirp.cli.output.cli_error`). The service layer itself never
knows about exit codes.
"""


class ServiceError(Exception):
    """Base for all service-layer failures.

    :param message: human-readable message
    :param details: optional list of detail items (dicts or strings), e.g. the
        per-channel rejections from a validation gate
    """

    #: Stable machine code; overridden by subclasses.
    code = "error"

    def __init__(self, message, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or []


class UsageError(ServiceError):
    """Caller passed a bad/out-of-range argument."""
    code = "usage"


class ValidationError(ServiceError):
    """A channel (or image) failed a safety/compatibility gate."""
    code = "validation"


class HardwareError(ServiceError):
    """Serial / radio I/O failed."""
    code = "hardware"


class NetworkError(ServiceError):
    """An online source / query failed."""
    code = "network"


class NotFoundError(ServiceError):
    """Unknown model, missing file, unknown stock/place, etc."""
    code = "not_found"


class InternalError(ServiceError):
    """An unexpected failure inside warble or a driver (not the caller's)."""
    code = "internal"
