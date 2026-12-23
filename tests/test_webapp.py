"""Env-gated smoke tests for the read-only ITL web UI.

Skipped unless ITL_TEST_PATH points at a real .itl copy, like the rest of
the Python suite. Run with the app venv interpreter:

    ITL_TEST_PATH=tests/test_library.itl \
        .venv/bin/python -m unittest tests.test_webapp -v
"""

import os
import plistlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ITL_PATH = os.environ.get("ITL_TEST_PATH")

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - depends on the interpreter
    TestClient = None


@unittest.skipUnless(TestClient, "fastapi is not installed")
class QueryDetailTest(unittest.TestCase):
    def test_header_ranges_and_raw_values(self):
        from app.sections.mlqh import MIQH
        from main import Explorer

        raw = bytearray(228)
        raw[:4] = b"miqh"
        struct.pack_into("<III", raw, 4, 228, 228, 0)
        raw[0x11:0x14] = b"\x01\x02\x03"
        raw[0x70:0x78] = b"\x11\x01\x22\x33\x44\x55\x66\x77"
        raw[0x94] = 0x99
        record = MIQH(bytes(raw), 112)
        section = SimpleNamespace(offset=1000, header_len=96,
                                  inner_sections=[SimpleNamespace(inner_sections=[record])])
        explorer = Explorer.__new__(Explorer)
        explorer.itl = SimpleNamespace(inner_sections=[section])
        detail = explorer.query_detail(0, 0)
        fields = {field["label"]: field for field in detail["fields"]}
        self.assertEqual((fields["Kind high bytes"]["value"], fields["Kind high bytes"]["offset"]),
                         ("01 02 03", 0x11))
        self.assertEqual((fields["Bytes +0x72"]["value"], fields["Bytes +0x72"]["length"]),
                         ("22 33", 2))
        self.assertEqual(fields["Padding +0x94"]["length"], 80)
        self.assertTrue(fields["Padding +0x94"]["padding"])
        self.assertFalse(fields["Handler ID part 2"]["unknown"])
        self.assertEqual(fields["Time field · low 32 bits"]["offset"], 0x44)
        self.assertEqual(fields["Source descriptor · version"]["offset"], 0x4c)
        self.assertEqual(detail["offset"], 1208)


@unittest.skipUnless(TestClient, "fastapi is not installed")
class StatisticsTest(unittest.TestCase):
    def test_overview_empty(self):
        from main import overview_data

        self.assertEqual(overview_data([]), {"tracks": [], "albums": {}, "artists": []})

    def test_overview_album_rating_sources(self):
        from main import overview_data

        albums = [
            SimpleNamespace(album_id=i, rating=rating, rating_flag=flag)
            for i, (rating, flag) in enumerate([(0, 0), (80, 1), (100, 32)])
        ]
        section = SimpleNamespace(kind="mlah", inner_sections=[
            SimpleNamespace(inner_sections=albums)
        ])
        self.assertEqual(overview_data([section])["albums"], {
            "0": {"rating": 0, "source": None},
            "1": {"rating": 80, "source": "Manual"},
            "2": {"rating": 100, "source": "Computed"},
        })

    def test_empty(self):
        from main import library_statistics

        stats = library_statistics([])
        self.assertEqual(stats["total_plays"], 0)
        self.assertEqual(stats["never_played"], 0)
        self.assertEqual(sum(stats["ratings"].values()), 0)
        self.assertEqual(stats["most_played"], [])

    def test_main_list_only_and_nonstandard_ratings(self):
        from main import library_statistics

        items = [
            SimpleNamespace(
                fields={"artwork_key": i, "total_time_ms": 2000,
                        "play_count": count, "rating": rating},
                strings={"name": "Песня", "artist": "Исполнитель"},
            )
            for i, (count, rating) in enumerate([(0, 0), (3, 256), (3, 80), (5, 15)])
        ]
        stats = library_statistics([
            SimpleNamespace(kind="mlth", subtype=13, inner_sections=[SimpleNamespace(items=items)]),
            SimpleNamespace(kind="mlth", subtype=1, inner_sections=[SimpleNamespace(items=items)]),
        ])
        self.assertEqual(stats["duration_ms"], 8000)
        self.assertEqual(stats["total_plays"], 11)
        self.assertEqual(stats["never_played"], 1)
        self.assertEqual(stats["ratings"]["other"], 2)
        self.assertEqual(stats["ratings"]["0"], 1)
        self.assertEqual(stats["ratings"]["80"], 1)
        top = stats["most_played"]
        self.assertEqual([t["index"] for t in top], [3, 1, 2])
        self.assertEqual(top[0]["section"], "s1")
        self.assertEqual(top[0]["pid"], "0000000000000003")
        self.assertEqual(top[0]["title"], "Песня")

    def test_no_plays_or_ratings(self):
        from main import library_statistics

        item = SimpleNamespace(fields={"total_time_ms": 10, "play_count": 0, "rating": 0})
        stats = library_statistics([SimpleNamespace(kind="mlth", subtype=1, inner_sections=[SimpleNamespace(items=[item])])])
        self.assertEqual(stats["most_played"], [])
        self.assertEqual(stats["ratings"]["0"], 1)
        self.assertEqual(stats["never_played"], 1)


@unittest.skipUnless(TestClient, "fastapi is not installed")
class TrackSectionIntegrationTest(unittest.TestCase):
    def test_synthetic_track_data_flows_from_parsed_sections(self):
        from main import create_app, overview_data
        from app.sections.mlth import MLTH
        from tests.test_parser import make_list_payload, make_mhoh, make_mith, make_synthetic_itl

        record = make_mith(fields={0x10: ("<I", 7), 0x80: ("<Q", 42)},
                           mhohs=make_mhoh(2, "Track"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.itl"
            path.write_bytes(make_synthetic_itl(make_list_payload(record)))
            app = create_app(path)
            explorer = app.state.explorer
            section = explorer.itl.inner_sections[1]
            child = section.inner_sections[0]
            self.assertIsInstance(child, MLTH)
            track = child.items[0]
            section_view = explorer.sections()[1]
            self.assertEqual(section_view["item_count"], child.item_count)
            self.assertEqual(section_view["first_item_offset"], track.offset)
            self.assertEqual(section_view["record_header_len"], track.header_len)
            self.assertEqual(section_view["first_record_end"], track.end - section.offset)
            self.assertEqual(explorer.tracks(1)[0]["title"], "Track")
            self.assertEqual(overview_data(explorer.itl.inner_sections)["tracks"][0]["pid"],
                             "000000000000002A")
            self.assertEqual(explorer._hex_range("s1-t-0")[1:3],
                             (track.offset, track.total_len))
            self.assertEqual(explorer._hex_range("s1-records")[1:3],
                             (track.offset, track.total_len))
            endpoints = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}
            self.assertEqual(endpoints["/api/tracks/index"]("s1")["tracks"][0]["title"], "Track")
            self.assertEqual(endpoints["/api/tracks/detail"]("s1", 0)["offset"], track.offset)



@unittest.skipUnless(
    TestClient is not None,
    "fastapi is not installed in this interpreter (use .venv/bin/python)",
)
@unittest.skipUnless(
    ITL_PATH and Path(ITL_PATH).is_file(),
    "ITL_TEST_PATH is not set to an existing .itl file",
)
class WebappEndpointsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from main import create_app

        cls.client = TestClient(create_app(Path(ITL_PATH)))

    def test_summary(self):
        data = self.client.get("/api/summary").json()
        self.assertGreater(data["file"]["size"], 0)
        self.assertGreaterEqual(data["header"]["counts"]["tracks"], 0)
        self.assertEqual(data["header"]["counts"]["sections"], len(
            self.client.get("/api/sections").json()["sections"]
        ))
        self.assertGreater(data["body"]["logical_size"], data["file"]["size"])

    def test_statistics_and_top_track_identity(self):
        explorer = self.client.app.state.explorer
        stats = self.client.get("/api/summary").json()["statistics"]
        items = [item for s in explorer.itl.inner_sections
                 if s.kind == "mlth" and s.subtype == 1 for item in s.inner_sections[0].items]
        self.assertEqual(sum(stats["ratings"].values()), len(items))
        self.assertEqual(stats["duration_ms"], sum(t.fields["total_time_ms"] for t in items))
        plays = [t.fields["play_count"] for t in items]
        self.assertEqual(stats["total_plays"], sum(plays))
        self.assertEqual(stats["never_played"], plays.count(0))
        self.assertEqual([t["plays"] for t in stats["most_played"]],
                         sorted(filter(bool, plays), reverse=True)[:10])
        for track in stats["most_played"]:
            detail = self.client.get("/api/tracks/detail", params={
                "section": track["section"], "index": track["index"]
            }).json()
            self.assertEqual(track["pid"], detail["pid"])
            self.assertEqual(track["title"], detail["title"])

    def test_overview_main_tracks_and_albums(self):
        from app.utils import mac_epoch_to_dt

        data = self.client.get("/api/overview").json()
        sections = self.client.app.state.explorer.itl.inner_sections
        expected = [(f"s{i}", j, item) for i, s in enumerate(sections)
                    if s.kind == "mlth" and s.subtype == 1
                    for j, item in enumerate(s.inner_sections[0].items)]
        for track, (sid, position, item) in zip(data["tracks"], expected, strict=True):
            self.assertEqual((track["section"], track["index"]), (sid, position))
            self.assertEqual(track["pid"], f'{item.fields["artwork_key"]:016X}')
            for key in ("artist", "album", "album_artist", "genre"):
                self.assertEqual(track[key], item.strings.get(key, ""))
            for key in ("size_bytes", "play_count", "skip_count", "rating", "album_id"):
                self.assertEqual(track[key], item.fields[key])
            for key in ("date_added", "play_date"):
                stamp = item.fields[key]
                self.assertEqual(track[key], mac_epoch_to_dt(stamp).isoformat() if stamp else None)
            self.assertNotIn("location_path", track)
        albums = [a for s in sections if s.kind == "mlah"
                  for a in s.inner_sections[0].inner_sections]
        self.assertEqual({key: a["rating"] for key, a in data["albums"].items()},
                         {str(a.album_id): a.rating for a in albums})

    def test_artist_mhoh_fields_and_plists(self):
        from main import artist_mhoh_fields
        from app.sections.mhoh import MHOH

        records = [r for s in self.client.app.state.explorer.itl.inner_sections
                   if s.kind == "mlih" for r in s.inner_sections[0].inner_sections]
        count = 0
        for record in records:
            for child in record.inner_sections:
                fields = artist_mhoh_fields(child, record.offset)
                if child.type == 400:
                    name = next(f for f in fields if f["label"] == "Artist name")
                    self.assertEqual(name["value"], child.value)
                    self.assertEqual(name["offset"], child.data_offset - record.offset)
                    self.assertEqual(name["length"], child.data_len)
                if child.type == 402:
                    count += 1
                    plist = plistlib.loads(child.raw[child.header_len:])
                    url = next(f for f in fields if f["label"] == "Artwork URL (in plist)")
                    self.assertEqual(url["value"], plist["artworkInfo"]["store"]["url"])
                    self.assertEqual(url["offset"], child.payload_offset - record.offset)
                    self.assertEqual(url["length"], child.payload_len)
        self.assertGreater(count, 0)
        payload = b"<?xml broken"
        raw = b"mhoh" + struct.pack("<III", 24, 24 + len(payload), 402) + bytes(8) + payload
        fields = artist_mhoh_fields(MHOH(raw), 0)
        self.assertTrue(any(f["label"] == "Unparsed plist payload" for f in fields))

    def test_artist_overview_detail_and_hex(self):
        data = self.client.get("/api/overview").json()
        explorer = self.client.app.state.explorer
        expected = [(f"s{i}", j, record, section)
                    for i, section in enumerate(explorer.itl.inner_sections)
                    if section.kind == "mlih"
                    for j, record in enumerate(section.inner_sections[0].inner_sections)]
        self.assertTrue(expected)
        for entry, (sid, position, record, section) in zip(data["artists"], expected, strict=True):
            self.assertEqual(entry, {"section": sid, "index": position,
                                     "title": record.strings.get("artist_name?", "")})
        sid, position, record, section = expected[0]
        detail = self.client.get("/api/artists/detail", params={"section": sid, "index": position})
        self.assertEqual(detail.status_code, 200)
        detail = detail.json()
        self.assertEqual(detail["offset"], section.offset + section.header_len + record.offset)
        self.assertEqual(detail["size"], record.total_len)
        for field in detail["fields"]:
            self.assertLessEqual(field["offset"] + field["length"], record.total_len)
        raw = self.client.get("/api/hex", params={"node": f"{sid}-a-{position}", "length": 8192}).json()
        self.assertEqual(bytes.fromhex(raw["bytes"]), record.raw[:8192])
        for section_id, index in ((sid, len(expected) + 1), ("s99999", 0), ("s0", 0)):
            self.assertEqual(self.client.get("/api/artists/detail", params={"section": section_id, "index": index}).status_code, 404)
        self.assertEqual(self.client.get("/api/hex", params={"node": f"{sid}-a-999999"}).status_code, 404)

    def test_compact_index_and_detail(self):
        from app import MITH_BY_NAME

        for section in self.client.get("/api/sections").json()["sections"]:
            if section["kind"] != "mlth":
                continue
            sid = section["id"]
            index = self.client.get("/api/tracks/index", params={"section": sid}).json()
            self.assertEqual(index["count"], section["item_count"])
            self.assertEqual(len(index["tracks"]), index["count"])
            if not index["tracks"]:
                continue
            entry = index["tracks"][-1]
            self.assertEqual(set(entry), {"pid", "index", "title", "artist"})
            self.assertRegex(entry["pid"], r"^[A-F0-9]{16}$")
            position = index["count"] - 1
            detail = self.client.get("/api/tracks/detail", params={
                "section": sid, "index": position
            }).json()
            self.assertEqual({k: detail[k] for k in entry}, entry)
            self.assertTrue(detail["fields"])
            pid = MITH_BY_NAME["artwork_key"]
            raw = self.client.get("/api/hex", params={
                "node": f"{sid}-t-{position}", "offset": pid.offset, "length": pid.width
            }).json()
            self.assertEqual(raw["start"], detail["offset"] + pid.offset)
            self.assertEqual(bytes.fromhex(raw["bytes"])[::-1].hex().upper(), detail["pid"])

    def test_track_endpoints_validate_section_and_index(self):
        for endpoint in ("index", "detail"):
            for sid in ("bad", "s999999", "s0"):
                response = self.client.get("/api/tracks/" + endpoint,
                                           params={"section": sid, "index": 0})
                self.assertEqual(response.status_code, 404)
        section = self._first_track_section()
        for position, expected in ((-1, 422), (section["item_count"], 404)):
            response = self.client.get("/api/tracks/detail", params={
                "section": section["id"], "index": position
            })
            self.assertEqual(response.status_code, expected)

    def test_hex_body_coordinates(self):
        body = self.client.get("/api/summary").json()["body"]
        data = self.client.get("/api/hex", params={"node": "body"}).json()
        self.assertEqual(data["space"], "body")
        self.assertEqual(data["start"], 0)
        self.assertEqual(data["total"], body["decrypted_size"])

    def test_header_fields(self):
        header = self.client.get("/api/summary").json()["header"]
        fields = header["fields"]
        self.assertTrue(fields)
        self.assertEqual(fields[0]["offset"], 0)
        self.assertEqual(fields[0]["value"], "hdfm")
        # known fields plus unknown gaps must cover the whole envelope
        self.assertEqual(
            sum(f["length"] for f in fields), header["header_size"]
        )
        self.assertTrue(any(f["unknown"] for f in fields))
        pid = next(f for f in fields if f["name"] == "library_pid")
        raw = self.client.get(
            "/api/hex",
            params={"node": "header", "offset": pid["offset"], "length": pid["length"]},
        ).json()
        self.assertEqual(bytes.fromhex(raw["bytes"]).hex().upper(), header["library_pid"])

    def test_sections(self):
        sections = self.client.get("/api/sections").json()["sections"]
        self.assertTrue(sections)
        kinds = {s["kind"] for s in sections}
        self.assertIn("mfdh", kinds)
        self.assertIn("mlth", kinds)
        self.assertTrue(all(s["category"] for s in sections))

        tracks = [s for s in sections if s["kind"] == "mlth"]
        self.assertTrue(tracks)
        for section in tracks:
            self.assertIsNotNone(section["item_count"])
            self.assertTrue(section["fields"])
            names = {f["name"] for f in section["fields"]}
            self.assertIn("track_id", names)
            self.assertIn("name", names)
            # every mith field carries the byte range in the first record
            mith_fields = [f for f in section["fields"] if f["source"] == "mith"]
            self.assertTrue(all("first_offset" in f for f in mith_fields))
            # the first record end bounds the stable hex window per section
            self.assertGreater(section["first_record_end"], 0)
            self.assertLessEqual(section["first_record_end"], section["size"])

    def test_mlqh_inspection(self):
        section = next(s for s in self.client.get("/api/sections").json()["sections"]
                       if s["kind"] == "mlqh")
        sid = section["id"]
        self.assertGreater(section["item_count"], 0)
        self.assertTrue(any(f.get("value") == "700" for f in section["fields"]))
        index = self.client.get("/api/mlqh/index", params={"section": sid}).json()["records"]
        self.assertEqual(len(index), section["item_count"])
        detail = self.client.get("/api/mlqh/detail", params={"section": sid, "index": 0}).json()
        self.assertEqual(detail["title"], index[0]["title"])
        self.assertEqual(detail["offset"], section["first_item_offset"])
        self.assertTrue(any(f.get("group") == "mhoh 702" and f.get("value") for f in detail["fields"]))
        raw = self.client.get("/api/hex", params={"node": f"{sid}-q-0", "length": 4}).json()
        self.assertEqual(bytes.fromhex(raw["bytes"]), b"miqh")
        self.assertEqual(self.client.get("/api/mlqh/detail", params={"section": sid, "index": len(index)}).status_code, 404)
        self.assertEqual(self.client.get("/api/hex", params={"node": f"{sid}-q-{len(index)}"}).status_code, 404)

    def _first_track_section(self):
        sections = self.client.get("/api/sections").json()["sections"]
        return next(s for s in sections if s["kind"] == "mlth")

    def test_msdh_fields(self):
        sections = self.client.get("/api/sections").json()["sections"]
        self.assertTrue(sections)
        for section in sections:
            fields = section["msdh_fields"]
            self.assertTrue(fields)
            names = {f["name"] for f in fields}
            for expected in ("magic", "header_len", "total_len", "subtype"):
                self.assertIn(expected, names)
            # known fields plus the zero-padding gap tile the whole wrapper
            self.assertEqual(
                sum(f["length"] for f in fields), section["header_len"]
            )
            # every field carries an absolute range inside the section
            for field in fields:
                self.assertGreaterEqual(field["first_offset"], section["offset"])
                self.assertLessEqual(
                    field["first_offset"] + field["first_length"],
                    section["offset"] + section["size"],
                )

        # the wrapper magic is the first 4 bytes of the section dump
        first = sections[0]
        chunk = self.client.get(
            "/api/hex",
            params={"node": first["id"], "offset": 0, "length": 4},
        ).json()
        self.assertEqual(bytes.fromhex(chunk["bytes"]), b"msdh")
        subtype = next(f for f in first["msdh_fields"] if f["name"] == "subtype")
        self.assertIn(first["kind"], subtype["value"])

    def test_mfdh_fields(self):
        sections = self.client.get("/api/sections").json()["sections"]
        mfdh = next(s for s in sections if s["kind"] == "mfdh")
        fields = mfdh["fields"]
        self.assertTrue(fields)
        names = {f["name"] for f in fields}
        for expected in (
            "magic",
            "header_len",
            "uncompressed_len",
            "itunes_version",
            "library_pid",
            "track_count",
            "crypt_len",
            "timezone_offset_sec",
            "lib_update_timestamp",
        ):
            self.assertIn(expected, names)

        # known fields plus unknown gaps must tile the section payload
        self.assertEqual(
            sum(f["length"] for f in fields), mfdh["size"] - mfdh["header_len"]
        )
        # every field carries an absolute range inside the section
        for field in fields:
            self.assertIn("first_offset", field)
            self.assertGreaterEqual(field["first_offset"], mfdh["offset"])
            self.assertLessEqual(
                field["first_offset"] + field["first_length"],
                mfdh["offset"] + mfdh["size"],
            )
            self.assertTrue(field["value"])

        # the pid must agree with the summary, and its bytes must be the
        # ones the hex endpoint returns at the field's range
        pid = next(f for f in fields if f["name"] == "library_pid")
        summary_pid = self.client.get("/api/summary").json()["header"]["library_pid"]
        self.assertIn(summary_pid, pid["value"])
        chunk = self.client.get(
            "/api/hex",
            params={
                "node": mfdh["id"],
                "offset": pid["first_offset"] - mfdh["offset"],
                "length": pid["first_length"],
            },
        ).json()
        self.assertEqual(chunk["start"], pid["first_offset"])
        raw = bytes.fromhex(chunk["bytes"])
        self.assertEqual(f"{int.from_bytes(raw, 'little'):016X}", summary_pid)

    def test_tracks(self):
        section = self._first_track_section()
        data = self.client.get(
            "/api/tracks", params={"section": section["id"]}
        ).json()
        self.assertEqual(data["count"], section["item_count"])
        self.assertEqual(len(data["tracks"]), section["item_count"])

        track = data["tracks"][0]
        labels = {f["label"]: f for f in track["fields"]}
        self.assertIn("Track ID", labels)
        self.assertIn("Name", labels)

        # every field range must stay inside its record (catches unknown
        # mhoh types whose layout is not the text layout)
        for track in data["tracks"]:
            for field in track["fields"]:
                if field["offset"] is None:
                    continue
                self.assertGreaterEqual(field["offset"], 0)
                self.assertGreaterEqual(field["length"], 1)
                self.assertLessEqual(field["offset"] + field["length"], track["size"])

    def test_hex_track_and_field(self):
        section = self._first_track_section()
        track = self.client.get(
            "/api/tracks", params={"section": section["id"]}
        ).json()["tracks"][0]

        record = self.client.get(
            "/api/hex", params={"node": f"{section['id']}-t-0", "length": 16}
        ).json()
        self.assertEqual(record["start"], track["offset"])
        self.assertEqual(bytes.fromhex(record["bytes"])[:4], b"mith")

        name = next(f for f in track["fields"] if f["label"] == "Name")
        chunk = self.client.get(
            "/api/hex",
            params={
                "node": f"{section['id']}-t-0",
                "offset": name["offset"],
                "length": name["length"],
            },
        ).json()
        self.assertEqual(chunk["start"], track["offset"] + name["offset"])
        raw = bytes.fromhex(chunk["bytes"])
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = raw.decode("utf-16-le")
        self.assertEqual(decoded, name["value"])

    def test_tracks_rejects_non_track_section(self):
        response = self.client.get("/api/tracks", params={"section": "s0"})
        self.assertEqual(response.status_code, 404)

    def test_hex_rejects_unknown_track(self):
        section = self._first_track_section()
        response = self.client.get(
            "/api/hex", params={"node": f"{section['id']}-t-999999"}
        )
        self.assertEqual(response.status_code, 404)

    def test_hex_header(self):
        data = self.client.get("/api/hex", params={"node": "header"}).json()
        self.assertEqual(data["space"], "file")
        self.assertEqual(data["start"], 0)
        self.assertEqual(bytes.fromhex(data["bytes"])[:4], b"hdfm")

    def test_hex_section(self):
        sections = self.client.get("/api/sections").json()["sections"]
        section = next(s for s in sections if s["kind"] == "mlth")
        data = self.client.get(
            "/api/hex", params={"node": section["id"], "length": 64}
        ).json()
        self.assertEqual(data["space"], "body")
        self.assertEqual(data["length"], 64)
        # the section starts at the msdh wrapper; the mlth child follows
        self.assertEqual(bytes.fromhex(data["bytes"])[:4], b"msdh")

    def test_hex_section_crosses_wrapper_payload_boundary(self):
        explorer = self.client.app.state.explorer
        sections = explorer.sections()
        section = next(s for s in sections if s["kind"] == "mlth")
        boundary = section["header_len"]
        chunk = self.client.get(
            "/api/hex",
            params={
                "node": section["id"],
                "offset": boundary - 2,
                "length": 6,
            },
        ).json()
        # хвост нулевого паддинга msdh + магия дочерней секции mlth
        self.assertEqual(bytes.fromhex(chunk["bytes"]), b"\x00\x00mlth")
        self.assertEqual(chunk["start"], section["offset"] + boundary - 2)
        start = section["offset"] + boundary - 2
        self.assertEqual(
            bytes.fromhex(chunk["bytes"]),
            explorer.body[start:start + 6],
        )

    def test_hex_section_clamps_to_its_bytes(self):
        sections = self.client.get("/api/sections").json()["sections"]
        section = next(s for s in sections if s["kind"] == "mlth")
        chunk = self.client.get(
            "/api/hex",
            params={
                "node": section["id"],
                "offset": section["size"] - 4,
                "length": 8192,
            },
        ).json()
        # окно режется собственными байтами секции, а не соседями в теле
        self.assertEqual(chunk["length"], 4)
        self.assertEqual(chunk["total"], section["size"])

    def test_hex_records_and_field(self):
        sections = self.client.get("/api/sections").json()["sections"]
        section = next(s for s in sections if s["kind"] == "mlth")
        records = self.client.get(
            "/api/hex", params={"node": section["id"] + "-records", "length": 16}
        ).json()
        self.assertEqual(bytes.fromhex(records["bytes"])[:4], b"mith")

        field = self.client.get(
            "/api/hex", params={"node": section["id"] + "-f-track_id", "length": 4}
        ).json()
        self.assertEqual(field["length"], 4)

    def test_hex_rejects_unknown_node(self):
        response = self.client.get("/api/hex", params={"node": "nope"})
        self.assertEqual(response.status_code, 404)

    def test_index(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("<title>iTunX</title>", response.text)
        self.assertIn('alt="">iTunX</h1>', response.text)
        self.assertIn('role="switch" aria-label="Dark theme"', response.text)
        self.assertIn('href="#overview"', response.text)
        self.assertIn('role="tablist"', response.text)
        self.assertIn('role="tabpanel"', response.text)
        self.assertEqual(self.client.get("/app/static/overview.js").status_code, 200)
        self.assertLess(response.text.index('id="overview"'), response.text.index("<header>"))
        for asset in ("explorer.css", "explorer.js"):
            path = "/app/static/" + asset
            self.assertIn(path, response.text)
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_app_icon(self):
        page = self.client.get("/").text
        path = "/app/static/itunx.png"
        self.assertIn(f'<link rel="icon" type="image/png" href="{path}"', page)
        self.assertIn(f'<img class="logo" src="{path}"', page)
        icon = self.client.get(path)
        self.assertEqual(icon.status_code, 200)
        self.assertEqual(icon.headers["content-type"], "image/png")
        self.assertTrue(icon.content.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()

@unittest.skipUnless(TestClient and ITL_PATH, "requires FastAPI and ITL_TEST_PATH")
class PlaylistInspectionTest(unittest.TestCase):
    def test_album_index_details_and_hex(self):
        from fastapi import HTTPException
        from main import create_app

        app = create_app(Path(ITL_PATH))
        explorer = app.state.explorer
        routes = {route.path: route.endpoint for route in app.routes if hasattr(route, 'endpoint')}
        section = next(s for s in explorer.sections() if s['kind'] == 'mlah')
        sid = section['id']
        records = routes['/api/albums/index'](sid)['records']
        self.assertEqual(len(records), section['item_count'])
        self.assertGreater(len(records), 0)
        index = next(i for i, record in enumerate(records) if record['children'])
        detail = routes['/api/albums/detail'](sid, index)
        self.assertEqual(detail['title'], records[index]['title'])
        self.assertEqual(bytes.fromhex(explorer.hex_dump(f'{sid}-al-{index}', 0, 4)['bytes']), b'miah')
        self.assertEqual(explorer._hex_range(f'{sid}-al-{index}')[1:3], (detail['offset'], detail['size']))
        fields = {f['label']: f for f in detail['fields']}
        self.assertEqual((fields['Album ID']['offset'], fields['Album PID']['offset']), (16, 20))
        for child in detail['children']:
            node = f"{sid}-al-{index}-m-{child['index']}"
            self.assertEqual(bytes.fromhex(explorer.hex_dump(node, 0, 4)['bytes']), b'mhoh')
            self.assertEqual(explorer._hex_range(node)[1:3], (child['offset'], child['size']))
            if child['type'] == 300:
                self.assertEqual(next(f for f in child['fields'] if f['label'] == 'Album name')['value'], detail['title'])
        with self.assertRaises(HTTPException):
            routes['/api/albums/detail'](sid, len(records))
        with self.assertRaises(KeyError):
            explorer._hex_range(f'{sid}-al-{index}-m-{len(detail["children"])}')

    def test_activity_history_records_and_hex_ranges(self):
        from main import create_app

        explorer = create_app(Path(ITL_PATH)).state.explorer
        section = next(s for s in explorer.sections() if s['kind'] == 'mlrh')
        self.assertEqual(section['title'], 'Playlist Activity History')
        records = section['nested_records']
        self.assertGreater(len(records), 0)
        self.assertEqual(len(records), section['item_count'])
        for record in records:
            raw = bytes.fromhex(explorer.hex_dump(record['id'], 0, record['size'])['bytes'])
            self.assertEqual(raw[:4], b'mprh')
            self.assertEqual(explorer._hex_range(record['id'])[1:3], (record['offset'], len(raw)))
            fields = {field['label']: field for field in record['fields']}
            timestamp, counter, handler = struct.unpack_from('<IIQ', raw, 8)
            self.assertIn(str(timestamp), fields['Timestamp (since 1904)']['value'])
            self.assertEqual(fields['Playlist counter (meaning uncertain)']['value'], str(counter))
            self.assertEqual(fields['Handler ID']['value'], f'0x{handler:016X}')
            self.assertEqual([(fields[name]['offset'], fields[name]['length']) for name in
                              ('Timestamp (since 1904)', 'Playlist counter (meaning uncertain)', 'Handler ID')],
                             [(8, 4), (12, 4), (16, 8)])
        with self.assertRaises(KeyError):
            explorer._hex_range(f"{section['id']}-mr-{len(records)}")
        with self.assertRaises(KeyError):
            explorer._hex_range('s999999-mr-0')

    def test_activity_history_short_and_extended_records(self):
        from app.sections.msdh import MSDH
        from main import create_app

        explorer = create_app(Path(ITL_PATH)).state.explorer
        index = next(i for i, sec in enumerate(explorer.itl.inner_sections) if sec.kind == 'mlrh')
        short = struct.pack('<4sII', b'mprh', 13, 123) + b'\xAA'
        extended = struct.pack('<4sIIIQ', b'mprh', 28, 456, 7, 9) + b'abcd'
        payload = struct.pack('<4sII', b'mlrh', 12, 2) + short + extended
        frame = struct.pack('<4sIII', b'msdh', 16, 16 + len(payload), 15) + payload
        explorer.itl.inner_sections[index] = MSDH(frame, 0)
        records = explorer._build_sections()[index]['nested_records']
        self.assertEqual(len(records), 2)
        short_fields = {f['label']: f for f in records[0]['fields']}
        self.assertNotIn('Playlist counter (meaning uncertain)', short_fields)
        self.assertEqual((short_fields['Unknown header bytes']['offset'], short_fields['Unknown header bytes']['length']), (12, 1))
        long_fields = {f['label']: f for f in records[1]['fields']}
        self.assertEqual((long_fields['Unknown header bytes']['offset'], long_fields['Unknown header bytes']['length']), (24, 4))
        self.assertEqual(bytes.fromhex(explorer.hex_dump(records[1]['id'], 0, 4)['bytes']), b'mprh')

    def test_podcast_tree_records_and_hex_ranges(self):
        from main import create_app

        explorer = create_app(Path(ITL_PATH)).state.explorer
        section = next(s for s in explorer.sections() if s['kind'] == 'mlsh')
        self.assertEqual(section['title'], 'Podcast Settings')
        records = section['nested_records']
        self.assertEqual(len(records), section['item_count'])
        for record in records:
            self.assertEqual(bytes.fromhex(explorer.hex_dump(record['id'], 0, 4)['bytes']), b'msph')
            self.assertEqual(explorer._hex_range(record['id'])[1:3], (record['offset'], record['size']))
            for child in record['children']:
                self.assertEqual(bytes.fromhex(explorer.hex_dump(child['id'], 0, 4)['bytes']), b'mhoh')
                self.assertEqual(explorer._hex_range(child['id'])[1:3], (child['offset'], child['size']))
                if child['type'] == 800:
                    self.assertTrue(any(f['label'] == 'Property list' for f in child['fields']))
        with self.assertRaises(KeyError):
            explorer._hex_range(f"{section['id']}-ms-{len(records)}")

    def test_playlist_routes_and_section_metadata(self):
        from fastapi import HTTPException
        from main import create_app

        app = create_app(Path(ITL_PATH))
        explorer = app.state.explorer
        routes = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}
        sections = explorer.sections()
        section = next(s for s in sections if s["kind"] == "mlph" and s["item_count"])
        sid = section["id"]
        records = routes["/api/playlists/index"](sid)["records"]
        self.assertEqual(len(records), section["item_count"])
        detail = routes["/api/playlists/detail"](sid, 0)
        self.assertEqual(detail["title"], records[0]["title"])
        self.assertEqual(detail["offset"], section["first_item_offset"])
        self.assertTrue(any(f["label"] == "Playlist PID" for f in detail["fields"]))
        raw = explorer.hex_dump(f"{sid}-p-0", 0, 4)
        self.assertEqual(bytes.fromhex(raw["bytes"]), b"miph")
        with self.assertRaises(HTTPException):
            routes["/api/playlists/detail"](sid, len(records))
        with self.assertRaises(KeyError):
            explorer._hex_range(f"{sid}-p-{len(records)}")
        stsh = next(s for s in sections if s["kind"] == "stsh")
        self.assertEqual(stsh["title"], "Cloud Sync State")
        self.assertTrue(any(f["name"] == "Metadata count" for f in stsh["fields"]))
        self.assertEqual(next(s for s in sections if s["kind"] == "mlqh")["title"], "Play Queue History")

    def test_stsh_nested_plist_fields(self):
        from app.sections.msdh import MSDH
        from main import create_app

        app = create_app(Path(ITL_PATH))
        explorer = app.state.explorer
        index = next(i for i, sec in enumerate(explorer.itl.inner_sections) if sec.kind == "stsh")
        payload = plistlib.dumps({"enabled": True})
        mhoh = struct.pack("<4sIII", b"mhoh", 16, 16 + len(payload), 900) + payload
        stsh = struct.pack("<4sIII", b"stsh", 16, 0, 1) + mhoh
        frame = struct.pack("<4sIII", b"msdh", 16, 16 + len(stsh), 23) + stsh
        explorer.itl.inner_sections[index] = MSDH(frame, 0)
        section = explorer._build_sections()[index]
        fields = section["fields"]
        self.assertEqual(section["item_count"], 1)
        self.assertTrue(any(f.get("group") == "mhoh 900" and f.get("name") == "Property list" for f in fields))

@unittest.skipUnless(TestClient, 'requires FastAPI')
class PlaylistMetadataDisplayTest(unittest.TestCase):
    def test_podcast_plist_decoding_and_offsets(self):
        import json
        from app.sections.mhoh import MHOH
        from main import artist_mhoh_fields

        payload = plistlib.dumps({'title': 'Podcasts', 'podcasts': []})
        raw = struct.pack('<4sIII', b'mhoh', 16, 16 + len(payload), 800) + payload
        fields = artist_mhoh_fields(MHOH(raw, 200), 200)
        plist = next(f for f in fields if f['label'] == 'Property list')
        self.assertEqual(json.loads(plist['value'])['title'], 'Podcasts')
        self.assertEqual((plist['offset'], plist['length']), (16, len(payload)))

    def test_smart_criteria_plist_and_binary_payloads(self):
        import json
        from app.sections.mhoh import MHOH
        from main import artist_mhoh_fields

        criteria = bytearray(136)
        criteria[:4] = b'SLst'
        criteria[4:8] = b'\x00\x01\x00\x01'
        plist = plistlib.dumps({'tabViewMode': 3})
        for kind, payload in ((101, bytes(criteria)), (109, plist), (102, bytes(range(100)))):
            raw = struct.pack('<4sIII', b'mhoh', 16, 16 + len(payload), kind) + payload
            fields = artist_mhoh_fields(MHOH(raw, 200), 100, show_payload=True)
            preview = next(field for field in fields if field['label'] == 'Payload · hex')
            self.assertEqual(preview['group'], f'mhoh {kind}')
            self.assertEqual((preview['offset'], preview['length']), (116, len(payload)))
            self.assertFalse(preview['unknown'])
            if kind == 101:
                value = next(field['value'] for field in fields if field['label'] == 'Smart Criteria · SLst')
                self.assertEqual(json.loads(value)['rule_count'], 0)
            if kind == 109:
                value = next(field['value'] for field in fields if field['label'] == 'Property list')
                self.assertEqual(json.loads(value)['tabViewMode'], 3)
            if kind == 102:
                self.assertIn('100 B', preview['value'])

    def test_invalid_plist_and_criteria_preserve_payload(self):
        from app.sections.mhoh import MHOH
        from main import artist_mhoh_fields

        for kind in (101, 109):
            payload = b'not valid'
            raw = struct.pack('<4sIII', b'mhoh', 16, 16 + len(payload), kind) + payload
            fields = artist_mhoh_fields(MHOH(raw), 0, show_payload=True)
            self.assertEqual(next(f for f in fields if f['label'] == 'Payload · hex')['value'], payload.hex(' '))

    def test_playlist_fields_have_payload_relative_ranges(self):
        from app.sections.mhoh import MHOH
        from main import artist_mhoh_fields
        payload = bytearray(112)
        struct.pack_into('>I', payload, 8, 25)
        header = struct.pack('<4sIIIII', b'mhoh', 24, 136, 102, 4, 0)
        child = MHOH(header + payload, 200)
        fields = artist_mhoh_fields(child, 100, show_payload=True)
        by_label = {f['label']: f for f in fields}
        self.assertEqual((by_label['Limit']['value'], by_label['Limit']['offset']), ('25', 132))
        self.assertEqual((by_label['Header value +0x10 (meaning uncertain)']['value'],
                          by_label['Header value +0x10 (meaning uncertain)']['offset']), ('4', 116))
