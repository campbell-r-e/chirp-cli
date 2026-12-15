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

"""``query indianahamradio``. The fixtures are real rows from the site's
public JSON; HTTP is mocked, so nothing here touches the network."""

import json
import os
import shutil
import tempfile
import time
from unittest import mock

import pytest
import requests

from tests.unit import base
from chirp.cli import app
from chirp.cli.output import CliError, EXIT_NETWORK, EXIT_NOTFOUND
from chirp.drivers import generic_csv
from chirp.services import indianahamradio as iha
from chirp.services import program as program_service
from chirp.services.bands import BANDS

HERE = os.path.dirname(__file__)


def _load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


class FakeResponse:
    def __init__(self, data=None, status=200, etag='"abc"'):
        self.status_code = status
        self._data = data
        self.headers = {"ETag": etag} if etag else {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return json.loads(json.dumps(self._data))


class IhaBase(base.BaseTest):
    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir, True)
        self.cache = os.path.join(self.tempdir, "cache")
        os.makedirs(self.cache)
        p = mock.patch.object(iha, "cache_dir", return_value=self.cache)
        p.start()
        self.addCleanup(p.stop)
        self.listing = _load("iha-listing.json")
        self.county = _load("iha-delaware.json")
        self.parser = app.build_parser()

    def get(self, responses):
        """Patch requests.get to return/raise ``responses`` in order."""
        p = mock.patch("requests.get", side_effect=responses)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def out(self, name="out.csv"):
        return os.path.join(self.tempdir, name)

    def run_cli(self, *extra):
        out = self.out()
        args = self.parser.parse_args(
            ["--json", "query", "indianahamradio", "-o", out] + list(extra))
        return out, args.func(args)

    def memories(self, path):
        radio = generic_csv.CSVRadio(path)
        lo, hi = radio.get_features().memory_bounds
        mems = [radio.get_memory(i) for i in range(lo, hi + 1)]
        return {m.name + "@%d" % m.freq: m for m in mems if not m.empty}


class TestMapping(IhaBase):
    def mem(self, call, **kw):
        rows = [r for r in iha.statewide_rows(self.listing)
                if r["call"] == call and
                all(r[k] == v for k, v in kw.items())]
        self.assertEqual(len(rows), 1, call)
        mode = iha._channel_mode(rows[0]["modes"])
        return iha.row_to_memory(rows[0], mode)

    def test_hz_offset_and_tone(self):
        m = self.mem("W9EFU")
        self.assertEqual(m.freq, 145170000)
        self.assertEqual((m.duplex, m.offset), ("-", 600000))
        self.assertEqual((m.tmode, m.rtone), ("Tone", 103.5))
        self.assertEqual(m.mode, "FM")
        self.assertEqual(m.name, "W9EFU")

    def test_positive_and_large_offsets(self):
        plus = [r for r in iha.statewide_rows(self.listing)
                if r["offset"] == 600000][0]
        m = iha.row_to_memory(plus, "FM")
        self.assertEqual((m.duplex, m.offset), ("+", 600000))
        rows = [r for r in iha.statewide_rows(self.listing)
                if r["offset"] == -25000000]
        m = iha.row_to_memory(rows[0], "FM")
        self.assertEqual((m.duplex, m.offset), ("-", 25000000))

    def test_missing_offset_tone_and_mode_defaults(self):
        m = self.mem("K9MRT")
        self.assertEqual(m.duplex, "")
        self.assertEqual(m.tmode, "")
        self.assertEqual(m.mode, "FM")

    def test_decode_makes_tsql_or_cross(self):
        row = iha.listing_row({"callsign": "X", "frequency": 146940000,
                               "encode": 100.0, "decode": 100.0})
        m = iha.row_to_memory(row, "FM")
        self.assertEqual((m.tmode, m.ctone), ("TSQL", 100.0))
        row = iha.listing_row({"callsign": "X", "frequency": 146940000,
                               "encode": 100.0, "decode": 110.9})
        m = iha.row_to_memory(row, "FM")
        self.assertEqual(m.tmode, "Cross")
        self.assertEqual((m.rtone, m.ctone), (100.0, 110.9))

    def test_invalid_tone_is_dropped(self):
        row = iha.listing_row({"callsign": "X", "frequency": 146940000,
                               "encode": 99.9})
        self.assertEqual(iha.row_to_memory(row, "FM").tmode, "")

    def test_kinds(self):
        kinds = {r["call"]: r["kind"]
                 for r in iha.statewide_rows(self.listing)}
        self.assertEqual(kinds["N9IAA"], iha.COORDINATOR)
        self.assertEqual(kinds["N9UMJ"], iha.UNCONFIRMED)
        self.assertEqual(kinds["W9EFU"], iha.CLUB)
        self.assertIn("coordinator", self.mem("N9IAA").comment)
        self.assertIn("unconfirmed", self.mem("N9UMJ").comment)
        self.assertIn("Clifty", self.mem("W9EFU").comment)

    def test_city_suffix_stripped_and_name_falls_back_to_city(self):
        self.assertEqual(iha._city("Valparaiso, IN USA"), "Valparaiso")
        row = iha.listing_row({"callsign": "", "city": "Muncie, IN USA",
                               "frequency": 146940000})
        self.assertEqual(iha.row_to_memory(row, "FM").name, "Muncie")

    def test_mode_words(self):
        self.assertEqual(iha._channel_mode(iha._modes("FM/Fusion")), "FM")
        self.assertEqual(iha._channel_mode(iha._modes("DMR")), "DMR")
        self.assertEqual(iha._channel_mode(iha._modes("Fusion")), "DN")
        self.assertEqual(iha._channel_mode(iha._modes("D-STAR")), "DV")
        self.assertIsNone(iha._channel_mode(iha._modes("P25")))


class TestCountyRows(IhaBase):
    def test_county_units_and_dedupe(self):
        rows = iha.county_rows(self.county)
        by_freq = {}
        for r in rows:
            by_freq.setdefault(r["freq"], []).append(r)
        # 146.73 is in both lists: kept once, as the club row.
        self.assertEqual(len(by_freq[146730000]), 1)
        self.assertEqual(by_freq[146730000][0]["kind"], iha.CLUB)
        # coordinator-only machine is added
        self.assertEqual(by_freq[145490000][0]["kind"], iha.COORDINATOR)
        r = by_freq[145190000][0]
        self.assertEqual((r["offset"], r["enc"], r["call"]),
                         (-600000, ("Tone", 123.0), "KD9SZA"))
        self.assertEqual(by_freq[441825000][0]["offset"], 5000000)

    def test_bare_sign_uses_standard_offset_and_dcs(self):
        by_freq = {r["freq"]: r for r in iha.county_rows(self.county)}
        self.assertEqual(by_freq[147330000]["offset"], 600000)
        self.assertEqual(by_freq[444450000]["enc"], ("DTCS", 465))
        self.assertEqual(by_freq[444450000]["offset"], 5000000)

    def test_club_row_is_filled_from_coordinator_row(self):
        data = json.loads(json.dumps(self.county))
        club = [r for r in data["repeaters"] if r["freq"] == "146.730"][0]
        club.update({"tone": "", "offset": ""})
        club.pop("call", None)
        club.pop("irc", None)
        rows = [r for r in iha.county_rows(data) if r["freq"] == 146730000]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["kind"], iha.CLUB)
        self.assertEqual(r["enc"], ("Tone", 127.3))      # from coordinator
        self.assertEqual(r["offset"], -600000)
        self.assertEqual(r["call"], "WB9HXG")

    def test_club_values_win_over_coordinator(self):
        data = json.loads(json.dumps(self.county))
        club = [r for r in data["repeaters"] if r["freq"] == "146.730"][0]
        club["tone"] = "100.0"
        r = [r for r in iha.county_rows(data) if r["freq"] == 146730000][0]
        self.assertEqual(r["enc"], ("Tone", 100.0))

    def test_off_air_rows_are_skipped(self):
        mems, skipped, _ = iha.build_memories(iha.county_rows(self.county))
        self.assertEqual(skipped, {"off_air": 1})
        self.assertNotIn(444550000, [m.freq for m in mems])


class TestFilters(IhaBase):
    def build(self, **kw):
        return iha.build_memories(iha.statewide_rows(self.listing), **kw)

    def test_invalid_frequency_and_unsupported_mode_are_counted(self):
        mems, skipped, sources = self.build()
        self.assertEqual(skipped, {"invalid_frequency": 1,
                                   "unsupported_mode": 1})
        self.assertEqual(len(mems), 10)
        self.assertEqual(sum(sources.values()), 10)

    def test_band_filter(self):
        mems, _, _ = self.build(bands=[BANDS["2m"]])
        self.assertTrue(mems)
        self.assertTrue(all(144e6 <= m.freq <= 148e6 for m in mems))

    def test_confirmed_only(self):
        mems, _, sources = self.build(confirmed_only=True)
        self.assertTrue(mems)
        for name in sources:
            self.assertNotIn("Indiana Repeater Council", name)
            self.assertNotIn("ARTSCIPUB", name)

    def test_modes_filter(self):
        mems, _, _ = self.build(modes=["DMR"])
        self.assertEqual({m.mode for m in mems}, {"DMR"})


class TestInferredOffset(IhaBase):
    CASES = [
        (145210000, -600000), (146010000, 600000), (146390000, 600000),
        (146640000, -600000), (146940000, -600000), (147000000, 600000),
        (147330000, 600000), (223920000, -1600000), (441825000, 5000000),
        (444375000, 5000000), (448000000, 5000000), (53190000, -1000000),
        (29660000, -100000), (927012500, -25000000),
    ]
    SIMPLEX = [146520000, 146400000, 147500000, 223500000, 446000000,
               52525000, 29600000, 145000000, 1293500000]

    def build(self, freq, offset=None):
        row = iha.listing_row({"callsign": "T1ST", "frequency": freq,
                               "offset": offset})
        used = []
        mems, _, _ = iha.build_memories([row], used=used)
        return mems[0], used[0]

    def test_inferred_from_band_plan(self):
        for freq, off in self.CASES:
            m, row = self.build(freq)
            self.assertEqual(
                (m.duplex, m.offset),
                ("+" if off > 0 else "-", abs(off)), freq)
            self.assertTrue(row["inferred"], freq)
            self.assertIn("offset inferred", m.comment)

    def test_simplex_and_out_of_range_not_inferred(self):
        for freq in self.SIMPLEX:
            m, row = self.build(freq)
            self.assertEqual(m.duplex, "", freq)
            self.assertFalse(row["inferred"], freq)
            self.assertNotIn("inferred", m.comment)

    def test_stated_offset_is_never_replaced(self):
        m, row = self.build(145210000, offset=-100000)
        self.assertEqual((m.duplex, m.offset), ("-", 100000))
        self.assertFalse(row["inferred"])

    def test_counts_in_result(self):
        self.get([FakeResponse(self.listing)])
        out, data = self.run_cli()
        self.assertEqual(data["offset_inferred"], 3)
        inferred = [m for m in self.memories(out).values()
                    if "offset inferred" in m.comment]
        self.assertEqual(len(inferred), 3)
        k9mrt = [m for m in self.memories(out).values()
                 if m.name == "K9MRT"][0]
        self.assertEqual((k9mrt.duplex, k9mrt.offset), ("-", 600000))


class TestFetch(IhaBase):
    URL = iha.BASE_URL + "/listingExport.json"

    def test_generic_user_agent_and_timeout(self):
        g = self.get([FakeResponse(self.listing)])
        iha.fetch_json(self.URL, "listingExport.json")
        kw = g.call_args.kwargs
        self.assertTrue(kw["headers"]["User-Agent"].startswith("warble/"))
        self.assertNotIn("CHIRP", kw["headers"]["User-Agent"])
        self.assertEqual(kw["timeout"], iha.TIMEOUT_SECONDS)

    def test_fresh_cache_makes_no_request(self):
        g = self.get([FakeResponse(self.listing)])
        iha.fetch_json(self.URL, "listingExport.json")
        iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(g.call_count, 1)

    def test_stale_cache_revalidates_with_etag(self):
        g = self.get([FakeResponse(self.listing, etag='"v1"'),
                      FakeResponse(None, status=304)])
        iha.fetch_json(self.URL, "listingExport.json")
        path = os.path.join(self.cache, "listingExport.json")
        old = time.time() - iha.MAX_AGE_SECONDS - 60
        os.utime(path, (old, old))
        data, _ = iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(g.call_args.kwargs["headers"]["If-None-Match"],
                         '"v1"')
        self.assertEqual(len(data["rows"]), len(self.listing["rows"]))
        # 304 refreshes the cache's age
        self.assertLess(time.time() - os.path.getmtime(path), 60)

    def test_stale_cache_replaced_on_200(self):
        new = dict(self.listing, rows=self.listing["rows"][:2])
        self.get([FakeResponse(self.listing), FakeResponse(new)])
        iha.fetch_json(self.URL, "listingExport.json")
        path = os.path.join(self.cache, "listingExport.json")
        os.utime(path, (1, 1))
        data, _ = iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(len(data["rows"]), 2)

    def test_stale_cache_used_when_server_unreachable(self):
        self.get([FakeResponse(self.listing),
                  requests.exceptions.ConnectionError("down")])
        iha.fetch_json(self.URL, "listingExport.json")
        os.utime(os.path.join(self.cache, "listingExport.json"), (1, 1))
        data, _ = iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(len(data["rows"]), len(self.listing["rows"]))

    def test_corrupt_cache_is_refetched(self):
        with open(os.path.join(self.cache, "listingExport.json"), "w") as f:
            f.write("{not json")
        g = self.get([FakeResponse(self.listing)])
        iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(g.call_count, 1)
        self.assertNotIn("If-None-Match", g.call_args.kwargs["headers"])

    def _stale_case(self, failure):
        self.get([FakeResponse(self.listing), failure])
        iha.fetch_json(self.URL, "listingExport.json")
        old = time.time() - 30 * 3600
        os.utime(os.path.join(self.cache, "listingExport.json"), (old, old))
        data, stale = iha.fetch_json(self.URL, "listingExport.json")
        self.assertEqual(len(data["rows"]), len(self.listing["rows"]))
        self.assertAlmostEqual(stale["cache_age_hours"], 30.0, delta=0.2)
        return stale["reason"]

    def test_stale_reasons(self):
        self.assertEqual(self._stale_case(
            requests.exceptions.ConnectionError("down")), "network_error")

    def test_stale_on_http_error(self):
        self.assertEqual(self._stale_case(FakeResponse(None, status=503)),
                         "http_error")

    def test_stale_on_bad_json(self):
        self.assertEqual(self._stale_case(FakeResponse(None)),
                         "invalid_json")

    def test_current_data_is_not_stale(self):
        self.get([FakeResponse(self.listing)])
        _, stale = iha.fetch_json(self.URL, "listingExport.json")
        self.assertIsNone(stale)
        _, stale = iha.fetch_json(self.URL, "listingExport.json")   # cached
        self.assertIsNone(stale)

    def test_county_slug(self):
        self.assertEqual(iha.county_slug("St. Joseph"), "stjoseph")
        self.assertEqual(iha.county_slug("../etc"), "etc")


class TestCli(IhaBase):
    def test_statewide_csv_and_envelope_fields(self):
        g = self.get([FakeResponse(self.listing)])
        out, data = self.run_cli()
        self.assertTrue(g.call_args.args[0].endswith("/listingExport.json"))
        self.assertEqual(data["output"], out)
        self.assertEqual(data["count"], 10)
        self.assertEqual(data["scope"], "statewide")
        self.assertEqual(data["skipped_rows"], 2)
        self.assertEqual(data["skipped_reasons"],
                         {"invalid_frequency": 1, "unsupported_mode": 1})
        self.assertEqual(data["credit"], self.listing["_credit"])
        self.assertTrue(data["sources"])
        self.assertEqual(data["offset_inferred"], 3)
        self.assertEqual(data["offset_unknown"], 0)
        self.assertFalse(data["stale"])
        # round trips through the generic CSV loader
        self.assertEqual(len(self.memories(out)), data["count"])

    def test_county_uses_county_file(self):
        g = self.get([FakeResponse(self.county)])
        out, data = self.run_cli("--county", "Delaware", "--bands", "2m")
        self.assertTrue(
            g.call_args.args[0].endswith("/counties/delaware.json"))
        self.assertEqual(data["scope"], "county")
        self.assertEqual(data["county"], "Delaware")
        self.assertIn("Indiana Repeater Council", data["credit"][0]["terms"])
        self.assertTrue(all(144e6 <= m.freq <= 148e6
                            for m in self.memories(out).values()))

    def test_stale_cache_is_flagged_in_result_and_warned(self):
        self.get([FakeResponse(self.listing)])
        self.run_cli()
        old = time.time() - 50 * 3600
        os.utime(os.path.join(self.cache, "listingExport.json"), (old, old))
        self.get([requests.exceptions.ConnectionError("down")])
        out = self.out("stale.csv")
        args = self.parser.parse_args(
            ["query", "indianahamradio", "-o", out])
        with mock.patch("sys.stderr") as err:
            data = args.func(args)
        self.assertTrue(data["stale"])
        self.assertEqual(data["stale_reason"], "network_error")
        self.assertAlmostEqual(data["cache_age_hours"], 50.0, delta=0.2)
        warned = "".join(c.args[0] for c in err.write.call_args_list)
        self.assertIn("warning", warned)
        self.assertIn("network_error", warned)

    def test_no_human_warning_in_json_mode(self):
        self.get([FakeResponse(self.listing)])
        self.run_cli()
        old = time.time() - 50 * 3600
        os.utime(os.path.join(self.cache, "listingExport.json"), (old, old))
        self.get([requests.exceptions.ConnectionError("down")])
        with mock.patch("sys.stderr") as err:
            _, data = self.run_cli()
        self.assertTrue(data["stale"])
        err.write.assert_not_called()

    def test_confirmed_only_flag(self):
        self.get([FakeResponse(self.listing)])
        _, data = self.run_cli("--confirmed-only")
        self.assertTrue(data["confirmed_only"])
        self.assertTrue(all("Indiana Repeater" not in s
                            for s in data["sources"]))

    def test_band_alias(self):
        self.get([FakeResponse(self.listing)])
        _, data = self.run_cli("--band", "70cm")
        self.assertGreater(data["count"], 0)

    def test_unknown_county_is_not_found(self):
        self.get([FakeResponse(None, status=404)])
        with self.assertRaises(CliError) as cm:
            self.run_cli("--county", "Atlantis")
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_network_error_is_exit_5(self):
        self.get([requests.exceptions.ConnectionError("down")])
        with self.assertRaises(CliError) as cm:
            self.run_cli()
        self.assertEqual(cm.exception.exit_code, EXIT_NETWORK)
        self.assertEqual(cm.exception.code, "network")

    def test_http_error_is_exit_5(self):
        self.get([FakeResponse(None, status=503)])
        with self.assertRaises(CliError) as cm:
            self.run_cli()
        self.assertEqual(cm.exception.exit_code, EXIT_NETWORK)

    def test_nothing_matched_is_not_found(self):
        self.get([FakeResponse(self.listing)])
        with self.assertRaises(CliError) as cm:
            self.run_cli("--bands", "23cm")
        self.assertEqual(cm.exception.exit_code, EXIT_NOTFOUND)

    def test_output_validates_for_a_common_radio(self):
        self.get([FakeResponse(self.listing)])
        out, data = self.run_cli("--bands", "2m,70cm", "--modes", "FM")
        planned = program_service.validate_channels("Baofeng_UV-5R", out)
        self.assertEqual(planned.failures, [])
        self.assertEqual(len(planned.results), data["count"])


@pytest.mark.network
class TestLive(IhaBase):
    def test_live_county(self):
        with mock.patch.object(iha, "cache_dir", return_value=self.cache):
            out = self.out("live.csv")
            data = iha.indianahamradio_to_csv(output=out, county="Delaware")
        self.assertGreater(data["count"], 0)
