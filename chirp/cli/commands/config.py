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

"""``warble config`` -- read/edit a radio's settings tree on an image.

Operates on a saved ``.img`` (download first, edit here, then upload/program).
Reuses the driver's own ``get_settings``/``set_settings`` -- no new radio
logic. ``set`` is dry-run by default and only writes the image with
``--confirm``.
"""

from chirp import settings as S
from chirp.cli import radio_io
from chirp.cli.output import (
    CliError, EXIT_USAGE, EXIT_VALIDATION, EXIT_NOTFOUND)


def register(sub):
    p = sub.add_parser("config", help="Read/edit radio settings on an image")
    ps = p.add_subparsers(dest="subcommand", required=True)

    lp = ps.add_parser("list", help="List settings in an image")
    lp.add_argument("file", help="Radio image (.img)")
    lp.add_argument("--group", help="Only paths starting with this prefix")
    lp.set_defaults(func=cmd_list, command_path="config.list")

    gp = ps.add_parser("get", help="Get one setting's value")
    gp.add_argument("file", help="Radio image (.img)")
    gp.add_argument("--name", required=True, help="Setting name or path")
    gp.set_defaults(func=cmd_get, command_path="config.get")

    sp = ps.add_parser("set", help="Set one setting's value on an image")
    sp.add_argument("file", help="Radio image (.img)")
    sp.add_argument("--name", required=True, help="Setting name or path")
    sp.add_argument("--value", required=True, help="New value")
    sp.add_argument("--confirm", action="store_true",
                    help="Required to write the change to the image")
    sp.set_defaults(func=cmd_set, command_path="config.set")


# ---- settings-tree helpers ---------------------------------------------

def _load(path):
    radio = radio_io.radio_from_image(path)
    try:
        settings = radio.get_settings()
    except Exception as e:
        raise CliError("this radio has no editable settings: %s" % e,
                       code="usage", exit_code=EXIT_USAGE)
    if not settings:
        raise CliError("this radio exposes no settings",
                       code="usage", exit_code=EXIT_USAGE)
    return radio, settings


def _walk(node, prefix=""):
    """Yield (path, RadioSetting) for every leaf setting in the tree."""
    for el in node:
        if isinstance(el, S.RadioSetting):
            yield prefix + el.get_name(), el
        elif isinstance(el, S.RadioSettingGroup):
            yield from _walk(el, prefix + el.get_name() + ".")


def _value_type(val):
    if isinstance(val, S.RadioSettingValueBoolean):
        return "boolean"
    if isinstance(val, S.RadioSettingValueInteger):
        return "integer"
    if isinstance(val, S.RadioSettingValueFloat):
        return "float"
    if isinstance(val, S.RadioSettingValueMap):
        return "map"
    if isinstance(val, S.RadioSettingValueList):
        return "list"
    if isinstance(val, S.RadioSettingValueString):
        return "string"
    return "value"


def _is_scalar(setting):
    return len(setting) == 1


def _describe(path, setting):
    out = {"path": path, "name": setting.get_name(),
           "label": setting.get_shortname()}
    if not _is_scalar(setting):
        out["type"] = "compound"
        out["settable"] = False
        return out
    val = setting.value
    vtype = _value_type(val)
    out["type"] = vtype
    out["settable"] = True
    if vtype == "boolean":
        out["value"] = bool(val.get_value())
    elif vtype == "integer":
        out["value"] = int(val.get_value())
        out["min"], out["max"] = val.get_min(), val.get_max()
    elif vtype in ("list", "map"):
        out["value"] = str(val.get_value())
        try:
            out["options"] = list(val.get_options())
        except Exception:
            pass
    else:
        out["value"] = str(val.get_value())
    return out


def _resolve(index, name):
    """Find one setting by full path or by bare name; error if ambiguous."""
    if name in index:
        return index[name]
    matches = [(p, s) for p, s in index.items()
               if s.get_name() == name or p.split(".")[-1] == name]
    if not matches:
        raise CliError("no setting named %r (see `config list`)" % name,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    if len(matches) > 1:
        paths = ", ".join(sorted(p for p, _ in matches))
        raise CliError(
            "ambiguous setting %r; use a full path (%s)" % (name, paths),
            code="usage", exit_code=EXIT_USAGE)
    return matches[0][1]


def _coerce(setting, raw):
    vtype = _value_type(setting.value)
    if vtype == "boolean":
        s = raw.strip().lower()
        if s in ("1", "true", "yes", "on", "y"):
            return True
        if s in ("0", "false", "no", "off", "n"):
            return False
        raise CliError("boolean value must be true/false (got %r)" % raw,
                       code="validation", exit_code=EXIT_VALIDATION)
    if vtype == "integer":
        try:
            return int(raw)
        except ValueError:
            raise CliError("integer value required (got %r)" % raw,
                           code="validation", exit_code=EXIT_VALIDATION)
    if vtype == "float":
        try:
            return float(raw)
        except ValueError:
            raise CliError("numeric value required (got %r)" % raw,
                           code="validation", exit_code=EXIT_VALIDATION)
    return raw


# ---- commands -----------------------------------------------------------

def cmd_list(args):
    _radio, settings = _load(args.file)
    items = []
    for path, setting in _walk(settings):
        if args.group and not path.startswith(args.group):
            continue
        items.append(_describe(path, setting))
    return {"file": args.file, "count": len(items), "settings": items}


def cmd_get(args):
    _radio, settings = _load(args.file)
    index = dict(_walk(settings))
    setting = _resolve(index, args.name)
    path = next(p for p, s in index.items() if s is setting)
    return {"file": args.file, "setting": _describe(path, setting)}


def cmd_set(args):
    radio, settings = _load(args.file)
    index = dict(_walk(settings))
    setting = _resolve(index, args.name)
    path = next(p for p, s in index.items() if s is setting)

    if not _is_scalar(setting):
        raise CliError("setting %r is compound and cannot be set here" % path,
                       code="usage", exit_code=EXIT_USAGE)
    if setting.has_apply_callback():
        raise CliError(
            "setting %r triggers a device action; use its dedicated command"
            % path, code="usage", exit_code=EXIT_USAGE)

    old = _describe(path, setting)["value"]
    new = _coerce(setting, args.value)
    try:
        setting.value = new                 # validates (range/options/etc.)
    except S.InvalidValueError as e:
        raise CliError("invalid value for %s: %s" % (path, e),
                       code="validation", exit_code=EXIT_VALIDATION)
    applied = _describe(path, setting)["value"]

    result = {"file": args.file, "path": path,
              "old": old, "new": applied}

    if not args.confirm:
        result["dry_run"] = True
        result["note"] = "re-run with --confirm to write the image"
        return result

    try:
        radio.set_settings(settings)
    except Exception as e:
        raise CliError("failed to apply setting: %s" % e,
                       code="validation", exit_code=EXIT_VALIDATION)
    radio_io.save_image_atomic(radio, args.file)
    result["written"] = True
    return result
