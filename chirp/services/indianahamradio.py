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

"""Headless indianahamradio.com repeater source.

Two public JSON datasets feed ``warble query indianahamradio``:

* ``/data/listingExport.json`` -- the statewide list. Each row has a
  frequency in **Hz**, an optional signed offset in **Hz**, an optional CTCSS
  ``encode`` tone, an optional ``mode`` string such as ``"FM/Fusion"`` and a
  ``description`` that credits the source. The source says what kind of row
  it is: a club's own page (club-confirmed), the Indiana Repeater Council
  (coordinator-only), or ARTSCIPUB (flagged ``unconfirmed``).
* ``/data/counties/<slug>.json`` -- one county. Its ``repeaters`` list holds
  club- or owner-confirmed machines (frequency and offset as MHz strings,
  e.g. ``"-0.6"``) and ``coordinated.repeaters`` holds the coordinator's
  records for the county.

Both are normalized to one row shape, filtered, converted to memories and
written with the same CSV harvest ``query repeaterbook`` uses, so the file
works unchanged with ``channels merge``, ``validate`` and ``program``.

Responses are cached under the config directory (``indianahamradio/``) with
the server's ETag, and revalidated with ``If-None-Match`` once the cache is
older than :data:`MAX_AGE_SECONDS`. Failures raise
:mod:`chirp.services.errors` exceptions.
"""

import collections
import json
import logging
import os
import re
import time

import requests

from chirp import chirp_common
from chirp import errors as chirp_errors
from chirp import platform as chirp_platform
from chirp.services import errors
from chirp.services import query as query_svc
from chirp.sources import base

LOG = logging.getLogger(__name__)

BASE_URL = "https://indianahamradio.com/data"
SITE = "indianahamradio.com"
MAX_AGE_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 30

#: Channel modes a query can select (names as the CSV stores them).
MODES = ["FM", "DMR", "DN", "DV"]

# Conventional repeater offset magnitudes, in Hz, for rows that give only a
# sign ("+" or "-") and no number.
_STANDARD_OFFSET_HZ = (
    ((144_000_000, 148_000_000), 600_000),
    ((222_000_000, 225_000_000), 1_600_000),
    ((420_000_000, 450_000_000), 5_000_000),
    ((902_000_000, 928_000_000), 25_000_000),
)

# Band-plan repeater offsets, used when a row states none: (lo_hz, hi_hz,
# offset_hz) over the repeater sub-bands only. Simplex and calling
# frequencies (146.52, 223.5, 446.0, 52.525, 29.6 ...) fall outside every
# range, so they stay simplex.
_BANDPLAN_OFFSETS = (
    (145_100_000, 145_500_000, -600_000),
    (146_000_000, 146_395_000, 600_000),
    (146_600_000, 146_995_000, -600_000),
    (147_000_000, 147_395_000, 600_000),
    (223_850_000, 225_000_000, -1_600_000),
    (442_000_000, 445_000_000, 5_000_000),
    (447_000_000, 450_000_000, 5_000_000),
    (440_000_000, 442_000_000, 5_000_000),
    (53_010_000, 53_990_000, -1_000_000),
    (51_000_000, 51_990_000, -1_000_000),
    (29_620_000, 29_680_000, -100_000),
    (927_000_000, 928_000_000, -25_000_000),
)

# Row kinds, from most to least trustworthy.
CLUB = "club"                  # a club's own page, or the owner, says so
COORDINATOR = "coordinator"    # only the state's repeater coordinator lists it
UNCONFIRMED = "unconfirmed"    # only a listing site; may be out of date

_MIN_HZ = 1_000_000
_MAX_HZ = 10_000_000_000


# ---- fetching and caching --------------------------------------------

def user_agent():
    """A generic ``warble/<version>`` agent; nothing about the user."""
    try:
        from importlib import metadata
        version = metadata.version("warble")
    except Exception:
        version = "unknown"
    return "warble/%s" % version


def cache_dir():
    path = chirp_platform.get_platform().config_file("indianahamradio")
    os.makedirs(path, exist_ok=True)
    return path


def _read_cache(path):
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_cache(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(json.dumps(data).encode("utf-8"))
    os.replace(tmp, path)


def _stale(cached, path, reason):
    """The ``stale`` record for a cache used because ``reason`` happened."""
    age = max(0.0, time.time() - os.path.getmtime(path))
    return {"reason": reason, "cache_age_hours": round(age / 3600, 1)}


def fetch_json(url, cache_name, missing_message=None):
    """Return ``(data, stale)`` for the JSON object at ``url``.

    A cache younger than :data:`MAX_AGE_SECONDS` is used as is. Otherwise the
    server is asked with ``If-None-Match``: ``304`` reuses (and refreshes) the
    cache, ``200`` replaces it. If the server cannot be reached, refuses, or
    sends bad JSON, an older cache is still better than nothing and is used.

    ``stale`` is ``None`` for current data. When an old cache had to be used
    instead, it is ``{"reason", "cache_age_hours"}`` with ``reason`` one of
    ``network_error``, ``http_error`` or ``invalid_json``.

    :raises errors.NotFoundError: on a 404 (``missing_message`` if given).
    :raises errors.NetworkError: on any other failure with no cache to use.
    """
    path = os.path.join(cache_dir(), cache_name)
    cached = _read_cache(path)
    if cached is not None:
        age = time.time() - os.path.getmtime(path)
        if 0 <= age < MAX_AGE_SECONDS:
            return cached, None

    headers = {"User-Agent": user_agent(), "Accept": "application/json"}
    if cached is not None and cached.get("_etag"):
        headers["If-None-Match"] = cached["_etag"]
    try:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    except requests.exceptions.RequestException as e:
        LOG.warning("could not reach %s: %s", SITE, e)
        if cached is not None:
            return cached, _stale(cached, path, "network_error")
        raise errors.NetworkError("could not reach %s: %s" % (SITE, e))

    if resp.status_code == 304 and cached is not None:
        os.utime(path, None)
        return cached, None
    if resp.status_code == 404:
        raise errors.NotFoundError(missing_message or "not found: %s" % url)
    if resp.status_code != 200:
        if cached is not None:
            return cached, _stale(cached, path, "http_error")
        raise errors.NetworkError(
            "%s returned HTTP %s for %s" % (SITE, resp.status_code, url))
    try:
        data = resp.json()
    except ValueError as e:
        if cached is not None:
            return cached, _stale(cached, path, "invalid_json")
        raise errors.NetworkError("%s sent invalid JSON: %s" % (SITE, e))
    if not isinstance(data, dict):
        raise errors.NetworkError("%s sent an unexpected response" % SITE)
    data["_etag"] = resp.headers.get("ETag")
    _write_cache(path, data)
    return data, None


def county_slug(county):
    """``"St. Joseph"`` -> ``"stjoseph"`` (the site's county file name)."""
    slug = re.sub(r"[^a-z0-9]", "", (county or "").lower())
    if not slug:
        raise errors.UsageError("county name is empty")
    return slug


# ---- normalizing the two shapes into one row -------------------------

def _hz(value):
    """A frequency in Hz from a number, or None when unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    hz = int(round(value))
    return hz if _MIN_HZ <= hz <= _MAX_HZ else None


def _source_name(description):
    """Who the row credits: the text between ``Source:`` and the URL."""
    m = re.match(r"\s*Source:\s*(.*?),\s*https?://", description or "")
    if m:
        return m.group(1).strip()
    return (description or "").strip()[:60] or "unknown"


def _city(value):
    return re.sub(r",\s*[A-Z]{2}\s+USA\s*$", "", value or "").strip()


def _standard_offset(freq_hz):
    for (lo, hi), off in _STANDARD_OFFSET_HZ:
        if lo <= freq_hz <= hi:
            return off
    return None


def bandplan_offset(freq_hz):
    """The band-plan repeater offset for ``freq_hz``, or None (simplex)."""
    for lo, hi, off in _BANDPLAN_OFFSETS:
        if lo <= freq_hz <= hi:
            return off
    return None


def _county_offset_hz(text, freq_hz):
    """Offset Hz from a county row's MHz string; None when not stated."""
    text = (text or "").strip()
    if text in ("+", "-"):
        std = _standard_offset(freq_hz)
        if std is None:
            return None
        return std if text == "+" else -std
    try:
        return int(round(float(text) * 1_000_000))
    except ValueError:
        return None


def _tone(value):
    """``(kind, value)`` from a tone value, or ``(None, None)``.

    Accepts a CTCSS number or numeric string, or ``"DCS 465"``.
    """
    if isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        value = str(value)
    text = (value or "").strip()
    m = re.match(r"(?i)^(?:DCS|D)\s*(\d{2,3})$", text)
    if m:
        code = int(m.group(1))
        return ("DTCS", code) if code in chirp_common.DTCS_CODES else \
            (None, None)
    try:
        hz = round(float(text), 1)
    except ValueError:
        return None, None
    return ("Tone", hz) if hz in chirp_common.TONES else (None, None)


def _modes(value):
    """Set of mode words, e.g. ``"FM/Fusion"`` -> ``{"FM", "FUSION"}``."""
    if not value:
        return {"FM"}
    return {w.strip().upper() for w in str(value).split("/") if w.strip()}


def _row(**kw):
    row = {"call": "", "city": "", "freq": None, "offset": None,
           "enc": (None, None), "dec": (None, None), "modes": {"FM"},
           "kind": CLUB, "source": "", "status": None,
           "mode_stated": False, "inferred": False}
    row.update(kw)
    return row


def listing_row(item):
    """Normalize one ``listingExport.json`` row."""
    freq = _hz(item.get("frequency"))
    off = item.get("offset")
    off = int(round(off)) if (
        isinstance(off, (int, float)) and not isinstance(off, bool)) else None
    source = _source_name(item.get("description"))
    if item.get("unconfirmed"):
        kind = UNCONFIRMED
    elif source.startswith("Indiana Repeater Council"):
        kind = COORDINATOR
    else:
        kind = CLUB
    return _row(call=str(item.get("callsign") or "").strip(),
                city=_city(item.get("city")), freq=freq, offset=off,
                enc=_tone(item.get("encode")), dec=_tone(item.get("decode")),
                modes=_modes(item.get("mode")), kind=kind, source=source,
                mode_stated=bool(item.get("mode")))


def county_row(item, coordinated):
    """Normalize one county ``repeaters`` (or ``coordinated``) record."""
    freq = _hz(round(item["mhz"] * 1_000_000)) if isinstance(
        item.get("mhz"), (int, float)) and not isinstance(
        item.get("mhz"), bool) else None
    call = item.get("call")
    if isinstance(call, list):
        call = call[0] if call else ""
    if not call:
        call = (item.get("irc") or {}).get("call") or ""
    if coordinated:
        kind, source = COORDINATOR, "Indiana Repeater Council"
    else:
        kind = CLUB
        source = item.get("owner") or item.get("source") or "club"
    off = _county_offset_hz(item.get("offset"), freq) if freq else None
    status = item.get("status")
    return _row(call=str(call).strip(), city=(item.get("city") or "").strip(),
                freq=freq, offset=off, enc=_tone(item.get("tone")),
                modes=_modes(item.get("mode")), kind=kind, source=source,
                status=status or None, mode_stated=bool(item.get("mode")))


def statewide_rows(data):
    items = data.get("rows")
    if not isinstance(items, list):
        raise errors.NetworkError(
            "%s listing has no rows (unexpected format)" % SITE)
    return [listing_row(i) for i in items if isinstance(i, dict)]


def _fill_missing(row, other):
    """Fill what ``row`` lacks from ``other`` (a row for the same machine)."""
    for key in ("call", "city"):
        if not row[key]:
            row[key] = other[key]
    if row["enc"] == (None, None):
        row["enc"] = other["enc"]
    if row["dec"] == (None, None):
        row["dec"] = other["dec"]
    if row["offset"] is None:
        row["offset"] = other["offset"]
    if not row["mode_stated"] and other["mode_stated"]:
        row["modes"], row["mode_stated"] = other["modes"], True


def county_rows(data):
    """County rows, club/owner ones first.

    A coordinator record for a frequency a club row already has is not added
    as a second channel; it fills in whatever the club row lacks instead.
    """
    rows = [county_row(i, False) for i in data.get("repeaters") or []
            if isinstance(i, dict)]
    by_freq = {r["freq"]: r for r in rows if r["freq"]}
    for i in (data.get("coordinated") or {}).get("repeaters") or []:
        if not isinstance(i, dict):
            continue
        r = county_row(i, True)
        if r["freq"] and r["freq"] in by_freq:
            _fill_missing(by_freq[r["freq"]], r)
            continue
        rows.append(r)
        if r["freq"]:
            by_freq[r["freq"]] = r
    return rows


# ---- rows -> memories ------------------------------------------------

def _channel_mode(modes):
    """The channel mode for a row's mode set, or None if unrepresentable."""
    if "FM" in modes:
        return "FM"
    for word, mode in (("DMR", "DMR"), ("FUSION", "DN"), ("D-STAR", "DV")):
        if word in modes:
            return mode
    return None


def _comment(row):
    parts = [row["city"], row["source"]]
    if row["kind"] == UNCONFIRMED:
        parts.append("unconfirmed")
    elif row["kind"] == COORDINATOR:
        parts.append("coordinator listing")
    if row["inferred"]:
        parts.append("offset inferred")
    return "; ".join(p for p in parts if p)


def row_to_memory(row, mode):
    m = chirp_common.Memory()
    m.freq = row["freq"]
    try:
        m.tuning_step = chirp_common.required_step(m.freq)
    except chirp_errors.InvalidDataError as e:
        LOG.debug(e)
    if row["offset"]:
        m.duplex = "+" if row["offset"] > 0 else "-"
        m.offset = abs(row["offset"])
    ekind, eval_ = row["enc"]
    dkind, dval = row["dec"]
    chirp_common.split_tone_decode(
        m, (ekind, eval_, "N"), (dkind, dval, "N"))
    m.mode = mode
    m.name = row["call"] or row["city"]
    m.comment = _comment(row)
    return m


def build_memories(rows, bands=None, modes=None, confirmed_only=False,
                   used=None):
    """Filter ``rows`` and convert them.

    Rows with no offset get the band-plan offset (``inferred`` is set on
    them). ``used``, if given, receives the rows that became channels.

    :returns: ``(memories, skipped, sources)`` where ``skipped`` is a
        ``{reason: count}`` dict for rows that could not be used, and
        ``sources`` counts the kept rows per credited source.
    """
    memories = []
    skipped = collections.Counter()
    sources = collections.Counter()
    for row in rows:
        if row["freq"] is None:
            skipped["invalid_frequency"] += 1
            continue
        if row["status"]:
            skipped["off_air"] += 1
            continue
        if confirmed_only and row["kind"] != CLUB:
            continue
        if bands and not any(lo <= row["freq"] <= hi for lo, hi in bands):
            continue
        mode = _channel_mode(row["modes"])
        if mode is None:
            skipped["unsupported_mode"] += 1
            continue
        if modes and mode not in modes:
            continue
        if row["offset"] is None:
            off = bandplan_offset(row["freq"])
            if off is not None:
                row["offset"], row["inferred"] = off, True
        m = row_to_memory(row, mode)
        if used is not None:
            used.append(row)
        m.number = len(memories)
        memories.append(m)
        sources[row["source"]] += 1
    return memories, dict(skipped), dict(sources)


def offset_unknown(memories):
    """How many kept channels have no stated offset (programmed simplex)."""
    return sum(1 for m in memories if m.duplex == "")


# ---- the end-to-end operation ----------------------------------------

def indianahamradio_to_csv(*, output, county=None, bands=None, modes=None,
                           confirmed_only=False):
    """Fetch, filter and save indianahamradio.com repeaters as a CSV.

    :param county: a county name for that county's file; ``None`` for the
        statewide list.
    :param bands: list of ``(lo_hz, hi_hz)`` tuples.
    :param modes: channel mode names to keep (``FM``, ``DMR``, ...).
    :param confirmed_only: keep only rows a club's own page (or the owner)
        confirms; drops coordinator-only and unconfirmed listings.
    :returns: the CSV harvest dict plus ``source``, ``scope``, ``county``,
        ``confirmed_only``, ``generated``, ``credit``, ``sources``,
        ``skipped_rows`` (rows that could not be used), ``skipped_reasons``,
        ``offset_inferred`` (offset taken from the band plan),
        ``offset_unknown`` (no offset and not inferable: saved simplex) and
        ``stale`` (plus ``stale_reason`` and ``cache_age_hours`` when an old
        cache was used because the site could not be read).
    :raises errors.NetworkError: the site could not be read.
    :raises errors.NotFoundError: unknown county, or nothing matched.
    """
    modes = [m.upper() for m in modes] if modes else []
    for m in modes:
        if m not in MODES:
            raise errors.UsageError(
                "unknown mode %r (known: %s)" % (m, ", ".join(MODES)))
    if county:
        slug = county_slug(county)
        data, stale = fetch_json(
            "%s/counties/%s.json" % (BASE_URL, slug), "county-%s.json" % slug,
            missing_message="unknown Indiana county %r" % county)
        rows = county_rows(data)
        credit = [{"source": SITE, "terms": data.get("terms")}]
        scope = "county"
    else:
        data, stale = fetch_json("%s/listingExport.json" % BASE_URL,
                                 "listingExport.json")
        rows = statewide_rows(data)
        credit = data.get("_credit") or []
        scope = "statewide"

    used = []
    memories, skipped, sources = build_memories(
        rows, bands or [], modes, confirmed_only, used)
    if not memories:
        raise errors.NotFoundError(
            "no repeaters matched (%d rows read, %d unusable)" % (
                len(rows), sum(skipped.values())))

    radio = base.NetworkResultRadio()
    radio._memories = memories
    result = query_svc.harvest_to_csv(radio, output)
    result.update({
        "source": SITE,
        "scope": scope,
        "county": county,
        "confirmed_only": confirmed_only,
        "generated": data.get("generated") or data.get("_generated"),
        "credit": credit,
        "sources": sources,
        "skipped_rows": sum(skipped.values()),
        "skipped_reasons": skipped,
        "offset_inferred": sum(1 for r in used if r["inferred"]),
        "offset_unknown": offset_unknown(memories),
        "stale": stale is not None,
    })
    if stale:
        result["stale_reason"] = stale["reason"]
        result["cache_age_hours"] = stale["cache_age_hours"]
    return result
