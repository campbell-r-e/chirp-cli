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

"""Single-use, expiring write plans bound to the exact input files.

A write tool takes only a ``plan_id``. The plan was created by a preview call
and remembers the content hashes of every input file, so a write is refused
if anything changed, if the plan is old, or if it was already used.
"""

import hashlib
import os
import secrets
import time

DEFAULT_TTL_SECONDS = 600


class PlanError(Exception):
    """A plan was missing, expired, used, of the wrong kind, or stale."""

    def __init__(self, message, code="usage", reason="refused"):
        super().__init__(message)
        self.message = message
        self.code = code
        self.reason = reason


def file_sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError as e:
        raise PlanError("cannot read %r: %s" % (path, e),
                        code="not_found", reason="unreadable")
    return h.hexdigest()


class Plan:
    def __init__(self, kind, params, files, created):
        self.kind = kind
        self.params = params          # e.g. radio, port, backup_dir
        self.files = files            # name -> (absolute path, sha256)
        self.created = created


class PlanStore:
    """In-memory plans. Nothing is persisted; a restart forgets them all."""

    def __init__(self, ttl=DEFAULT_TTL_SECONDS, clock=time.monotonic):
        self.ttl = ttl
        self._clock = clock
        self._plans = {}

    @staticmethod
    def snapshot(files):
        """Hash ``files`` (name -> path) now. Take this BEFORE previewing."""
        return {name: (os.path.realpath(path),
                       file_sha256(os.path.realpath(path)))
                for name, path in files.items()}

    def create(self, kind, params, before):
        """Register a plan from a :meth:`snapshot` taken before the preview.

        The files are hashed again here; if any differ from the snapshot,
        something changed while the preview ran and no plan is issued.
        """
        for name, (path, digest) in before.items():
            if file_sha256(path) != digest:
                raise PlanError(
                    "%s changed while the preview ran (%s); run the "
                    "preview again" % (name, path), code="validation",
                    reason="file_changed")
        hashed = dict(before)
        self._purge()
        plan_id = secrets.token_urlsafe(16)
        self._plans[plan_id] = Plan(kind, dict(params), hashed, self._clock())
        return plan_id

    def consume(self, plan_id, kind):
        """Return the plan for a write, burning it either way.

        Raises :class:`PlanError` if it is unknown or already used, expired,
        for a different kind of write, or any input file changed since the
        preview. A plan is single-use even when the write then fails.
        """
        plan = self._plans.pop(plan_id, None)
        if plan is None:
            raise PlanError(
                "unknown, expired or already-used plan; run the preview "
                "again", reason="missing")
        if self._clock() - plan.created > self.ttl:
            raise PlanError(
                "plan expired after %d seconds; run the preview again"
                % self.ttl, reason="expired")
        if plan.kind != kind:
            raise PlanError("plan %s is for %s, not %s" % (
                plan_id, plan.kind, kind), reason="wrong_kind")
        for name, (path, digest) in plan.files.items():
            if file_sha256(path) != digest:
                raise PlanError(
                    "%s changed since the preview (%s); run the preview "
                    "again" % (name, path), code="validation",
                    reason="file_changed")
        return plan

    def _purge(self):
        now = self._clock()
        for pid in [p for p, v in self._plans.items()
                    if now - v.created > self.ttl]:
            del self._plans[pid]
