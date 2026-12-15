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

"""The tool implementations, independent of the MCP SDK.

Every function takes fixed, typed parameters and returns warble's JSON
envelope (``status``/``command``/``data`` or ``error``). They call the same
service layer and command helpers the CLI uses; nothing here shells out,
re-implements validation, or builds an argv.

Backups are always on: no function accepts anything that turns them off.
"""

import logging
import os
import time
import types

from chirp.cli import output, radio_io
from chirp.mcp_server import plans
from chirp.services import errors as service_errors
from chirp.services import program as program_service

LOG = logging.getLogger("warble.mcp")

_PROGRAM = "program"
_UPLOAD = "upload_image"
_BOOT = "bootscreen_upload"

_ready = False


def _ensure_ready():
    """Same driver/environment setup the CLI does; once per process."""
    global _ready
    if not _ready:
        from chirp.cli import app
        app._load_commands()
        _ready = True


def _ns(**kw):
    """Argument object for a CLI command handler (never parsed from text)."""
    return types.SimpleNamespace(json=True, **kw)


def _ok(command, data):
    return {"status": "ok", "command": command, "data": data or {}}


def _fail(command, err):
    return {"status": "error", "command": command,
            "error": {"code": err.code, "message": err.message,
                      "details": err.details}}


def _run(command, func):
    """Run ``func`` and wrap its outcome in the warble envelope."""
    try:
        _ensure_ready()
        return _ok(command, func())
    except output.CliError as e:
        return _fail(command, e)
    except service_errors.ServiceError as e:
        return _fail(command, output.cli_error(e))
    except plans.PlanError as e:
        return _fail(command, output.CliError(
            e.message, code=e.code, details=[{"reason": e.reason}]))
    except Exception as e:
        LOG.exception("unhandled error in %s", command)
        return _fail(command, output.CliError(str(e), code="internal"))


def _new_output(path):
    """Outputs never replace an existing file."""
    radio_io.require_new_file(path)


class Tools:
    """All tools; holds the in-memory write plans."""

    def __init__(self, store=None):
        self.store = store or plans.PlanStore()
        # realpath -> sha256 of every file `download` saved in this process.
        # Same lifetime as the plan store: a restart forgets them.
        self._downloads = {}

    # ---- read-only -------------------------------------------------

    def radios_list(self, vendor=None):
        from chirp.cli.commands import radios
        return _run("radios.list",
                    lambda: radios.cmd_list(_ns(vendor=vendor)))

    def radios_detect(self, radio, port):
        from chirp.cli.commands import radios
        return _run("radios.detect", lambda: radios.cmd_detect(
            _ns(radio=radio, port=port)))

    def download(self, radio, port, output_path):
        from chirp.cli.commands import download

        def go():
            _new_output(output_path)
            data = download.cmd_download(_ns(
                radio=radio, port=port, output=output_path))
            real = os.path.realpath(output_path)
            self._downloads[real] = plans.file_sha256(real)
            return data
        return _run("download", go)

    def query_repeaterbook(self, state, output_path, country="United States",
                           lat=None, lon=None, dist=None, bands=None,
                           modes=None, service="amateur", text_filter=None,
                           open_only=False, fm_convert=False):
        from chirp.cli.commands import query

        def go():
            _new_output(output_path)
            return query.cmd_repeaterbook(_ns(
                country=country, state=state, lat=lat, lon=lon, dist=dist,
                bands=bands, modes=modes, service=service,
                filter=text_filter, open_only=open_only,
                fm_convert=fm_convert, output=output_path))
        return _run("query.repeaterbook", go)

    def query_indianahamradio(self, output_path, county=None, bands=None,
                              modes=None, clubs_only=False):
        from chirp.cli.commands import query

        def go():
            _new_output(output_path)
            return query.cmd_indianahamradio(_ns(
                county=county, bands=bands, modes=modes,
                confirmed_only=clubs_only, output=output_path))
        return _run("query.indianahamradio", go)

    def channels_list(self, file):
        from chirp.cli.commands import channels
        return _run("channels.list",
                    lambda: channels.cmd_list(_ns(file=file)))

    def channels_merge(self, base, output_path, add=None, stock=None,
                       dedup=False):
        from chirp.cli.commands import channels

        def go():
            _new_output(output_path)
            return channels.cmd_merge(_ns(
                base=base, add=list(add or []), stock=list(stock or []),
                dedup=dedup, output=output_path))
        return _run("channels.merge", go)

    def channels_validate(self, file, for_model):
        from chirp.cli.commands import channels
        return _run("channels.validate", lambda: channels.cmd_validate(
            _ns(file=file, for_model=for_model)))

    def channels_list_stock(self):
        from chirp.cli.commands import channels
        return _run("channels.list-stock",
                    lambda: channels.cmd_list_stock(_ns()))

    def channels_import_stock(self, name, output_path):
        from chirp.cli.commands import channels

        def go():
            _new_output(output_path)
            return channels.cmd_import_stock(_ns(
                name=name, output=output_path))
        return _run("channels.import-stock", go)

    def config_list(self, file, group=None):
        from chirp.cli.commands import config
        return _run("config.list", lambda: config.cmd_list(
            _ns(file=file, group=group)))

    def config_get(self, file, name):
        from chirp.cli.commands import config
        return _run("config.get", lambda: config.cmd_get(
            _ns(file=file, name=name)))

    def bootscreen_info(self, radio):
        from chirp.cli.commands import bootscreen
        return _run("bootscreen.info",
                    lambda: bootscreen.cmd_info(_ns(radio=radio)))

    # ---- previews: hand out single-use plan ids --------------------

    def program_dry_run(self, image, csv, radio=None, port=None,
                        backup_dir=None):
        def go():
            files = {"image": image, "csv": csv}
            before = self.store.snapshot(files)
            bdir = _check_backup_dir(backup_dir, image, radio)
            data = program_service.program_channels(
                image, csv, radio=radio, port=port, confirm=False,
                dry_run=True)
            data["backup_dir"] = bdir
            data.update(self._plan(
                _PROGRAM, {"radio": radio, "port": port,
                           "backup_dir": bdir}, before))
            return data
        return _run("program.dry_run", go)

    def upload_image_preview(self, radio, port, image, backup_image):
        from chirp.cli.commands import upload

        def go():
            self._need_download(backup_image)
            before = self.store.snapshot(
                {"image": image, "backup_image": backup_image})
            self._check_backup_image(radio, image, backup_image)
            data = upload.cmd_upload(_ns(
                radio=radio, port=port, image=image, confirm=False))
            data.update(_backup_fields(before))
            data.update(self._plan(
                _UPLOAD, {"radio": radio, "port": port}, before))
            return data
        return _run("upload.preview", go)

    def bootscreen_preview(self, radio, port, image, backup_image):
        from chirp.cli.commands import bootscreen

        def go():
            self._need_download(backup_image)
            before = self.store.snapshot(
                {"image": image, "backup_image": backup_image})
            self._check_backup_image(radio, image, backup_image)
            data = bootscreen.cmd_upload(_ns(
                radio=radio, port=port, image=image, confirm=False))
            data.update(_backup_fields(before))
            data.update(self._plan(
                _BOOT, {"radio": radio, "port": port}, before))
            return data
        return _run("bootscreen.preview", go)

    def _need_download(self, backup_image):
        """The SHA-256 recorded when `download` saved this file, or refuse."""
        recorded = self._downloads.get(
            os.path.realpath(backup_image)) if backup_image else None
        if recorded is None:
            raise output.CliError(
                "backup_image must be a file saved by the `download` tool "
                "in this session (got %r); run `download` for this radio "
                "first and pass the file it saved" % (backup_image,),
                code="usage")
        return recorded

    def _check_backup_image(self, radio, image, backup_image):
        """A raw write needs a recent download of this radio as its backup.

        The backup must be a file this server's ``download`` saved (so a
        fresh copy of some old image cannot pass), unchanged since, saved in
        the last 30 minutes, the same radio model, and different content from
        the image being written.
        """
        rclass = radio_io.resolve_radio_class(radio)
        real = os.path.realpath(backup_image)
        recorded = self._need_download(backup_image)
        if plans.file_sha256(real) != recorded:
            raise output.CliError(
                "backup_image %r changed after it was downloaded; run "
                "`download` again" % backup_image, code="usage")
        age = time.time() - os.path.getmtime(real)
        if age > MAX_BACKUP_AGE_SECONDS:
            raise output.CliError(
                "backup_image is %d minutes old; run `download` again so "
                "the backup is from the last 30 minutes" % (age // 60),
                code="usage")
        radio_io.require_image_matches(rclass, real)
        if real == os.path.realpath(image) or (
                plans.file_sha256(image) == recorded):
            raise output.CliError(
                "backup_image has the same contents as the image being "
                "uploaded, so it is not a backup of what is on the radio; "
                "run `download` first", code="usage")

    def _plan(self, kind, params, before):
        plan_id = self.store.create(kind, params, before)
        return {"plan_id": plan_id,
                "plan_expires_in_seconds": self.store.ttl,
                "plan_note": "single use; valid only while the input files "
                             "stay unchanged"}

    # ---- writes: take ONLY a plan id -------------------------------

    def program_write(self, plan_id):
        def go():
            plan = self.store.consume(plan_id, _PROGRAM)
            image = plan.files["image"][0]
            csv = plan.files["csv"][0]
            radio, port = plan.params["radio"], plan.params["port"]
            backup_path = os.path.join(
                plan.params["backup_dir"],
                radio_io.backup_name(_backup_label(radio, image),
                                     radio_io.backup_timestamp()))
            # Exactly `program --confirm`, backup always on.
            data = program_service.program_channels(
                image, csv, radio=radio, port=port, confirm=True,
                dry_run=False, backup=True, backup_path=backup_path,
                verify=True)
            data["summary"] = (
                "wrote %d channel(s) to %s via %s (image %s)" % (
                    data["written"], radio or "image file",
                    port or "no port", image))
            return data
        return _run("program.write", go)

    def upload_image(self, plan_id):
        from chirp.cli.commands import upload

        def go():
            plan = self.store.consume(plan_id, _UPLOAD)
            image = plan.files["image"][0]
            try:
                data = upload.cmd_upload(_ns(
                    radio=plan.params["radio"], port=plan.params["port"],
                    image=image, confirm=True, no_verify=False))
            except output.CliError as e:
                # The radio was written; tell the caller where the restore
                # point is, as `program` does.
                e.details.insert(0, {"backup": plan.files["backup_image"][0]})
                raise
            data.update(_backup_fields(plan.files))
            data["summary"] = "uploaded image %s to %s via %s" % (
                image, plan.params["radio"], plan.params["port"])
            return data
        return _run("upload.write", go)

    def bootscreen_upload(self, plan_id):
        from chirp.cli.commands import bootscreen

        def go():
            plan = self.store.consume(plan_id, _BOOT)
            image = plan.files["image"][0]
            data = bootscreen.cmd_upload(_ns(
                radio=plan.params["radio"], port=plan.params["port"],
                image=image, confirm=True))
            data.update(_backup_fields(plan.files))
            data["summary"] = ("uploaded boot-screen image %s to %s via %s"
                               % (image, plan.params["radio"],
                                  plan.params["port"]))
            return data
        return _run("bootscreen.upload", go)

    def config_set(self, file, name, value):
        """Edit one setting in an image file (never touches a radio)."""
        from chirp.cli.commands import config

        def go():
            # Validate and compute old -> new before anything is touched.
            preview = config.cmd_set(_ns(
                file=file, name=name, value=value, confirm=False))
            backup = _copy_backup(file)
            result = config.cmd_set(_ns(
                file=file, name=name, value=value, confirm=True))
            result["backup"] = backup
            result["backup_source"] = "input_image"
            result["backup_note"] = (
                "the backup is a copy of the image before this edit")
            result["old"] = preview["old"]
            return result
        return _run("config.set", go)


MAX_BACKUP_AGE_SECONDS = 30 * 60


def _backup_label(radio, image):
    return radio or os.path.splitext(os.path.basename(image))[0]


def _check_backup_dir(backup_dir, image, radio):
    """The backup folder must exist, be writable and not hold the file."""
    bdir = os.path.realpath(
        backup_dir or os.path.dirname(os.path.realpath(image)))
    if not os.path.isdir(bdir):
        raise output.CliError("backup_dir %r is not a directory" % bdir,
                              code="usage")
    if not os.access(bdir, os.W_OK):
        raise output.CliError("backup_dir %r is not writable" % bdir,
                              code="usage")
    planned = os.path.join(bdir, radio_io.backup_name(
        _backup_label(radio, image), radio_io.backup_timestamp()))
    if os.path.lexists(planned):
        raise output.CliError(
            "the planned backup file %r already exists; wait a second or "
            "choose another backup_dir" % planned, code="usage")
    return bdir


def _backup_fields(files):
    return {"backup": files["backup_image"][0],
            "backup_source": "radio_download",
            "backup_note": ("a download of the radio taken before this "
                            "write, in a separate port session")}


def _copy_backup(path):
    """Timestamped, never-overwritten copy of ``path`` next to it."""
    path = os.path.realpath(path)
    label = os.path.splitext(os.path.basename(path))[0]
    dest = os.path.join(os.path.dirname(path), radio_io.backup_name(
        label, radio_io.backup_timestamp()))
    radio_io.require_new_file(dest)
    with open(path, "rb") as src, open(dest, "xb") as dst:
        dst.write(src.read())
        dst.flush()
        os.fsync(dst.fileno())
    return dest
