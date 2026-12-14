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

"""``warble channels`` -- list/edit/validate channel CSVs. (Phase 3)

The working format is the generic channel CSV; ``generic_csv.CSVRadio`` is the
container. The column contract is ``chirp_common.Memory.CSV_FORMAT`` -- we
never hand-format CSV, always going through ``CSVRadio.save()``.
"""

from importlib.resources import files

from chirp import chirp_common, import_logic
from chirp.drivers import generic_csv
from chirp.cli import radio_io
from chirp.cli.output import (
    CliError, EXIT_USAGE, EXIT_VALIDATION, EXIT_NOTFOUND)


# ---- registration -------------------------------------------------------

def register(sub):
    p = sub.add_parser("channels", help="List/edit/validate channel CSVs")
    ps = p.add_subparsers(dest="subcommand", required=True)

    lp = ps.add_parser("list", help="List channels in a CSV or .img")
    lp.add_argument("file", help="CSV or .img file")
    lp.set_defaults(func=cmd_list, command_path="channels.list")

    sp = ps.add_parser("set", help="Set fields on a channel in a CSV")
    sp.add_argument("file", help="CSV file (created if missing)")
    sp.add_argument("--number", type=int, required=True,
                    help="Channel number to set")
    _add_field_args(sp)
    sp.set_defaults(func=cmd_set, command_path="channels.set")

    ep = ps.add_parser("erase", help="Erase a channel in a CSV")
    ep.add_argument("file", help="CSV file")
    ep.add_argument("--number", type=int, required=True,
                    help="Channel number to erase")
    ep.set_defaults(func=cmd_erase, command_path="channels.erase")

    mp = ps.add_parser("merge", help="Merge CSV/img/stock sources -> one CSV")
    mp.add_argument("base", help="Base CSV or .img")
    mp.add_argument("--add", action="append", default=[],
                    help="Additional CSV to append (repeatable)")
    mp.add_argument("--stock", action="append", default=[],
                    help="Stock config name to append (repeatable)")
    mp.add_argument("--dedup", action="store_true",
                    help="Drop duplicate (freq, tmode, rtone, mode)")
    mp.add_argument("-o", "--output", required=True, help="Output CSV path")
    mp.set_defaults(func=cmd_merge, command_path="channels.merge")

    vp = ps.add_parser("validate",
                       help="Offline safety preview against a radio model")
    vp.add_argument("file", help="CSV file to validate")
    vp.add_argument("--for", dest="for_model", required=True,
                    metavar="MODEL", help="Target radio model")
    vp.set_defaults(func=cmd_validate, command_path="channels.validate")

    ip = ps.add_parser("import-stock", help="Copy a stock config into a CSV")
    ip.add_argument("--name", required=True, help="Stock config name")
    ip.add_argument("-o", "--output", required=True, help="Output CSV path")
    ip.set_defaults(func=cmd_import_stock,
                    command_path="channels.import-stock")

    lsp = ps.add_parser("list-stock", help="List available stock configs")
    lsp.set_defaults(func=cmd_list_stock, command_path="channels.list-stock")


def _add_field_args(sp):
    sp.add_argument("--name")
    sp.add_argument("--freq", help="Frequency, e.g. 146.520")
    sp.add_argument("--mode", help="Mode, e.g. FM/NFM/AM")
    sp.add_argument("--duplex", help="Duplex: +, -, or empty")
    sp.add_argument("--offset", help="Duplex offset, e.g. 0.600")
    sp.add_argument("--tmode", help="Tone mode: '', Tone, TSQL, DTCS, Cross")
    sp.add_argument("--rtone", type=float, help="Transmit (encode) tone")
    sp.add_argument("--ctone", type=float, help="Squelch (decode) tone")
    sp.add_argument("--dtcs", type=int, help="DTCS code")
    sp.add_argument("--dtcs-polarity", dest="dtcs_polarity",
                    help="DTCS polarity: NN, NR, RN, RR")
    sp.add_argument("--tuning-step", dest="tuning_step", type=float,
                    help="Tuning step in kHz")
    sp.add_argument("--comment", help="Free-text comment")


# ---- helpers ------------------------------------------------------------

MEM_FIELDS = ("name", "freq", "duplex", "offset", "tmode", "rtone", "ctone",
              "dtcs", "dtcs_polarity", "rx_dtcs", "cross_mode", "mode",
              "tuning_step", "skip", "comment")


def _mem_to_dict(mem):
    out = {"number": mem.number}
    for field in MEM_FIELDS:
        out[field] = getattr(mem, field, None)
    return out


def _open_any(path):
    """Open a CSV or .img by extension."""
    if path.lower().endswith(".img"):
        return radio_io.radio_from_image(path)
    return radio_io.radio_from_csv(path)


def _iter_memories(radio):
    lo, hi = radio.get_features().memory_bounds
    for i in range(lo, hi + 1):
        mem = radio.get_memory(i)
        if not mem.empty:
            yield mem


def _find_stock(name):
    want = name.lower().removesuffix(".csv")
    root = files("chirp") / "stock_configs"
    for entry in root.iterdir():
        if entry.name.lower().endswith(".csv") and \
                entry.name.lower().removesuffix(".csv") == want:
            return entry
    return None


def _load_csv(path_or_traversable):
    radio = generic_csv.CSVRadio(None)
    radio.clear()
    radio.load(str(path_or_traversable))
    return radio


# ---- commands -----------------------------------------------------------

def cmd_list(args):
    radio = _open_any(args.file)
    mems = [_mem_to_dict(m) for m in _iter_memories(radio)]
    return {"file": args.file, "count": len(mems), "channels": mems}


def _open_or_new_csv(path):
    """Open an existing CSV, or an empty container to be saved at ``path``."""
    import os
    if os.path.exists(path):
        return radio_io.radio_from_csv(path)
    radio = generic_csv.CSVRadio(None)
    radio.clear()
    return radio


def cmd_set(args):
    radio = _open_or_new_csv(args.file)
    try:
        mem = radio.get_memory(args.number)
    except Exception:
        mem = chirp_common.Memory()
    if mem.empty:
        mem = chirp_common.Memory()
    mem.number = args.number
    mem.empty = False

    updates = {
        "name": args.name,
        "duplex": args.duplex,
        "tmode": args.tmode,
        "rtone": args.rtone,
        "ctone": args.ctone,
        "dtcs": args.dtcs,
        "dtcs_polarity": args.dtcs_polarity,
        "tuning_step": args.tuning_step,
        "comment": args.comment,
        "mode": args.mode,
    }
    try:
        if args.freq is not None:
            mem.freq = chirp_common.parse_freq(args.freq)
        if args.offset is not None:
            mem.offset = chirp_common.parse_freq(args.offset)
        for field, value in updates.items():
            if value is not None:
                setattr(mem, field, value)
    except ValueError as e:
        raise CliError("invalid value: %s" % e,
                       code="validation", exit_code=EXIT_VALIDATION)

    radio.set_memory(mem)
    radio.save(args.file)
    return {"file": args.file, "number": args.number,
            "channel": _mem_to_dict(radio.get_memory(args.number))}


def cmd_erase(args):
    radio = radio_io.radio_from_csv(args.file)
    radio.erase_memory(args.number)
    radio.save(args.file)
    return {"file": args.file, "erased": args.number}


def cmd_merge(args):
    out = generic_csv.CSVRadio(None)
    out.clear()
    seen = set()
    n = 0

    def dupe_key(m):
        return (m.freq, m.tmode, m.rtone, m.mode)

    def append_from(radio):
        nonlocal n
        for m in _iter_memories(radio):
            if args.dedup:
                key = dupe_key(m)
                if key in seen:
                    continue
                seen.add(key)
            m.number = n
            out.set_memory(m)
            n += 1

    append_from(_open_any(args.base))
    for extra in args.add:
        append_from(radio_io.radio_from_csv(extra))
    for stock in args.stock:
        src = _find_stock(stock)
        if src is None:
            raise CliError("unknown stock config %r" % stock,
                           code="not_found", exit_code=EXIT_NOTFOUND)
        append_from(_load_csv(src))

    out.save(args.output)
    return {"output": args.output, "count": n, "deduped": args.dedup}


def cmd_validate(args):
    dst = _fresh_radio(args.for_model)
    src = radio_io.radio_from_csv(args.file)
    srf = src.get_features()
    results = []
    errors_ = 0
    for m in _iter_memories(src):
        try:
            import_logic.import_mem(dst, srf, m)
            results.append({"number": m.number, "ok": True})
        except import_logic.DestNotCompatible as e:
            errors_ += 1
            results.append({"number": m.number, "ok": False,
                            "reason": str(e)})
    data = {"for": args.for_model, "total": len(results),
            "errors": errors_, "channels": results}
    if errors_:
        raise CliError(
            "%d channel(s) incompatible with %s" % (errors_, args.for_model),
            code="validation", exit_code=EXIT_VALIDATION,
            details=[c for c in results if not c["ok"]])
    return data


def cmd_import_stock(args):
    src = _find_stock(args.name)
    if src is None:
        raise CliError("unknown stock config %r" % args.name,
                       code="not_found", exit_code=EXIT_NOTFOUND)
    radio = _load_csv(src)
    radio.save(args.output)
    count = sum(1 for _ in _iter_memories(radio))
    return {"output": args.output, "stock": args.name, "count": count}


def cmd_list_stock(args):
    root = files("chirp") / "stock_configs"
    names = sorted(e.name[:-4] for e in root.iterdir()
                   if e.name.lower().endswith(".csv"))
    return {"stock": names, "count": len(names)}


def _fresh_radio(model):
    """Instantiate a driver with no serial/image, for offline validation.

    A clone-mode driver built with no pipe has no memory map, so its
    ``get_memory`` would fail. ``import_mem`` only calls ``get_memory`` to
    diff against the *current* slot's immutable policy; for an offline preview
    there is no current memory, so we shim it to report every slot empty. The
    real band/mode safety checks live in ``validate_memory`` and are
    unaffected.
    """
    rclass = radio_io.resolve_radio_class(model)
    try:
        radio = rclass(None)
    except Exception as e:
        raise CliError(
            "cannot instantiate %s for validation: %s" % (model, e),
            code="usage", exit_code=EXIT_USAGE)

    if not isinstance(radio, chirp_common.LiveRadio):
        try:
            radio.get_memory(0)
        except Exception:
            def _empty_slot(number):
                m = chirp_common.Memory()
                m.number = number
                m.empty = True
                return m
            radio.get_memory = _empty_slot
    return radio
