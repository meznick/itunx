"""Env-gated smoke tests for the read-only ITL web UI.

Skipped unless ITL_TEST_PATH points at a real .itl copy, like the rest of
the Python suite. Run with the app venv interpreter:

    ITL_TEST_PATH=tests/test_library.itl \
        .venv/bin/python -m unittest tests.test_webapp -v
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ITL_PATH = os.environ.get("ITL_TEST_PATH")

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - depends on the interpreter
    TestClient = None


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
        self.assertIn("ITL Explorer", response.text)

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
