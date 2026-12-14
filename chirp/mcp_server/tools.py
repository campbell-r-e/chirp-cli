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
            return download.cmd_download(_ns(
                radio=radio, port=port, output=output_path))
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
            data = program_service.program_channels(
                image, csv, radio=radio, port=port, confirm=False,
                dry_run=True)
            data.update(self._plan(
                _PROGRAM, {"radio": radio, "port": port,
                           "backup_dir": backup_dir},
                {"image": image, "csv": csv}))
            return data
        return _run("program.dry_run", go)

    def upload_image_preview(self, radio, port, image):
        from chirp.cli.commands import upload

        def go():
            data = upload.cmd_upload(_ns(
                radio=radio, port=port, image=image, confirm=False))
            data.update(self._plan(
                _UPLOAD, {"radio": radio, "port": port}, {"image": image}))
            return data
        return _run("upload.preview", go)

    def bootscreen_preview(self, radio, port, image):
        from chirp.cli.commands import bootscreen

        def go():
            data = bootscreen.cmd_upload(_ns(
                radio=radio, port=port, image=image, confirm=False))
            data.update(self._plan(
                _BOOT, {"radio": radio, "port": port}, {"image": image}))
            return data
        return _run("bootscreen.preview", go)

    def _plan(self, kind, params, files):
        plan_id = self.store.create(kind, params, files)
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
            label = radio or os.path.splitext(os.path.basename(image))[0]
            backup_dir = plan.params["backup_dir"] or os.path.dirname(image)
            backup_path = os.path.join(backup_dir, radio_io.backup_name(
                label, radio_io.backup_timestamp()))
            # Exactly `program --confirm`, backup always on.
            return program_service.program_channels(
                image, csv, radio=radio, port=port, confirm=True,
                dry_run=False, backup=True, backup_path=backup_path)
        return _run("program.write", go)

    def upload_image(self, plan_id):
        from chirp.cli.commands import upload

        def go():
            plan = self.store.consume(plan_id, _UPLOAD)
            data = upload.cmd_upload(_ns(
                radio=plan.params["radio"], port=plan.params["port"],
                image=plan.files["image"][0], confirm=True))
            data["backup"] = None
            data["backup_note"] = (
                "a raw restore has no pre-write backup: reading the radio "
                "first is not possible in the same session. Keep the image "
                "you are restoring from.")
            return data
        return _run("upload.write", go)

    def bootscreen_upload(self, plan_id):
        from chirp.cli.commands import bootscreen

        def go():
            plan = self.store.consume(plan_id, _BOOT)
            return bootscreen.cmd_upload(_ns(
                radio=plan.params["radio"], port=plan.params["port"],
                image=plan.files["image"][0], confirm=True))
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
