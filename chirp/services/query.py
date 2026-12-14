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

"""Headless RepeaterBook query operations.

This module owns three things:

* the geography validation rules (:func:`validate_geo`,
  :func:`validate_place`),
* the exact ``do_fetch`` parameter contract
  (:func:`build_repeaterbook_params`), and
* harvesting a fetched radio's memories into a round-trippable generic CSV
  (:func:`harvest_to_csv`).

``warble query repeaterbook`` calls :func:`repeaterbook_to_csv` (validate ->
build -> fetch -> harvest -> save). Failures raise
:mod:`chirp.services.errors` exceptions; neither this module nor its callers
below it import any UI code.

**Validator rules — this module is the source of truth.**

* latitude ``-90 .. 90``
* longitude ``-180 .. 180``
* distance ``0 .. 7000`` km
* country must be in :data:`chirp.sources.repeaterbook.COUNTRIES`; where
  RepeaterBook enumerates a country's states, the state must be in
  :data:`chirp.sources.repeaterbook.STATES`

These bounds were previously duplicated in the wxPython dialog's
``LatValidator`` / ``LonValidator`` / ``DistValidator``
(``chirp/wxui/query_sources.py``), which older design docs cite as the
source of truth. That file was deleted when the GUI was removed; the values
are restated here so the rules are not documented only by a dangling
reference.
"""

from chirp import chirp_common
from chirp.drivers import generic_csv
from chirp.sources import base, repeaterbook
from chirp.services import errors


def validate_geo(lat=None, lon=None, dist=None):
    """Validate proximity inputs; raise :class:`errors.UsageError` if bad."""
    if lat is not None and not (-90.0 <= lat <= 90.0):
        raise errors.UsageError("latitude must be between -90 and 90")
    if lon is not None and not (-180.0 <= lon <= 180.0):
        raise errors.UsageError("longitude must be between -180 and 180")
    if dist is not None and not (0 <= dist <= 7000):
        raise errors.UsageError("distance must be between 0 and 7000 km")


def validate_place(country, state):
    """Validate country/state against RepeaterBook's known set.

    :raises errors.NotFoundError: on an unknown country, or an unknown state
        for a country whose states RepeaterBook enumerates.
    """
    if country not in repeaterbook.COUNTRIES:
        raise errors.NotFoundError("unknown country %r" % country)
    states = repeaterbook.STATES.get(country)
    if states is not None and state not in states:
        raise errors.NotFoundError(
            "unknown state %r for %s" % (state, country))


def build_repeaterbook_params(*, country, state, lat, lon, dist, filter,
                              bands, modes, service, fmconv, openonly,
                              cached, service_display=None):
    """Assemble the dict ``RepeaterBook.do_fetch`` consumes.

    This is the single source of truth for the ``do_fetch`` param contract,
    so the schema can only change in one place.

    :param service: ``"gmrs"`` or ``""`` (empty for amateur), as do_fetch
        expects it.
    :param bands: list of ``(lo_hz, hi_hz)`` tuples (see
        :func:`chirp.services.bands.parse_bands`).
    :param modes: list of mode name strings.
    :param service_display: human label for the service; defaults to a title-
        cased ``service`` (or ``"Amateur"`` when empty).
    """
    if service_display is None:
        service_display = service.title() if service else "Amateur"
    return {
        "country": country,
        "state": state,
        "lat": lat,
        "lon": lon,
        "dist": dist,
        "filter": filter or "",
        "bands": bands,
        "modes": modes,
        "service": service,
        "service_display": service_display,
        "fmconv": fmconv,
        "openonly": openonly,
        "cached": cached,
    }


def fetch(radio, params, status=None):
    """Run ``radio.do_fetch`` with ``params``, wrapping failures.

    ``do_fetch`` mutates (pops keys off) the params dict, so it is handed a
    disposable copy -- the caller's dict is left intact.

    :param status: a :class:`chirp.sources.base.QueryStatus` for progress
        callbacks; a fresh throwaway is used when ``None``.
    :raises errors.NetworkError: if the underlying fetch fails.
    """
    if status is None:
        status = base.QueryStatus()
    try:
        radio.do_fetch(status, dict(params))
    except errors.ServiceError:
        raise
    except Exception as e:
        raise errors.NetworkError("repeaterbook query failed: %s" % e)


def harvest_to_csv(radio, output_path):
    """Write a fetched radio's memories to a generic CSV at ``output_path``.

    Memories whose serialized form does not match the generic-CSV column
    contract (notably DVMemory / D-STAR rows) are skipped and reported rather
    than written -- writing them would produce a file that will not reload.

    :returns: ``{"output", "count", "skipped", "skipped_channels"}`` where
        ``skipped_channels`` is a list of ``{name, mode, freq, reason}`` dicts.
    """
    lo, hi = radio.get_features().memory_bounds
    out = generic_csv.CSVRadio(None)
    out.clear()
    ncols = len(chirp_common.Memory.CSV_FORMAT)
    count = 0
    skipped = []
    for i in range(lo, hi + 1):
        mem = radio.get_memory(i)
        if mem.empty:
            continue
        if len(mem.to_csv()) != ncols:
            skipped.append({"name": mem.name, "mode": mem.mode,
                            "freq": mem.freq,
                            "reason": "not representable in generic CSV"})
            continue
        mem.number = count
        out.set_memory(mem)
        count += 1
    out.save(output_path)
    return {"output": output_path, "count": count,
            "skipped": len(skipped), "skipped_channels": skipped}


def repeaterbook_to_csv(*, country, state, output, lat=None, lon=None,
                        dist=None, bands=None, modes=None, service="",
                        filter="", fmconv=False, openonly=False, cached=None,
                        service_display=None, status=None):
    """End-to-end RepeaterBook -> CSV: validate, fetch, harvest, save.

    The CLI's ``query repeaterbook`` handler is a thin wrapper over this.

    :param service: ``"gmrs"`` or ``""`` (amateur).
    :param cached: pass ``None`` to derive it (cached results are only
        meaningful for a proximity query with lat/lon/dist all set).
    :returns: the :func:`harvest_to_csv` dict plus echoed
        ``{country, state, service, modes}``.
    """
    validate_geo(lat, lon, dist)
    validate_place(country, state)

    modes = list(modes) if modes else list(repeaterbook.MODES)
    if cached is None:
        cached = (lat is not None and lon is not None and
                  dist is not None)

    params = build_repeaterbook_params(
        country=country, state=state, lat=lat, lon=lon, dist=dist,
        filter=filter, bands=bands or [], modes=modes, service=service,
        fmconv=fmconv, openonly=openonly, cached=cached,
        service_display=service_display)

    radio = repeaterbook.RepeaterBook()
    fetch(radio, params, status)

    result = harvest_to_csv(radio, output)
    result.update({"country": country, "state": state,
                   "service": service or "amateur", "modes": modes})
    return result
