"""Tests for the app/parser.py parser and the app/sections records.

Synthetic tests never touch a real library; the live-library tests are
env-gated by ITL_TEST_PATH (the same convention as the Rust integration
tests) and only read the file.

Run with::

    ITL_TEST_PATH="/path/to/iTunes Library.itl" \\
        python3 -m unittest discover -s tests -v
"""

import os
import struct
import sys
import unittest
import zlib
import datetime as dt
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app import (
    MITH_FIELDS,
    UNKNOWN_STATIC_4_0C,
    UNKNOWN_STATIC_4_3C,
    UNKNOWN_STATIC_4_40,
    UNKNOWN_STATIC_4_50,
    UNKNOWN_STATIC_4_6C,
    MAX_CRYPT_LEN,
)
from app.parser import ITLHeader, ITL
from app.sections.mfdh import MFDH
from app.sections.mhgh import MHGH
from app.sections.mhoh import MHOH
from app.sections.miah import MIAH
from app.sections.mith import MITH
from app.sections.mlah import MLAH
from app.sections.mlih import MLIH
from app.sections.mlth import MLTH
from app.sections.miih import MIIH
from app.sections.msdh import MSDH
from app.sections.raw import Raw
from app.utils import mac_epoch_to_dt

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def make_msdh(subtype: int, payload: bytes, header_len: int = 0x60) -> bytes:
    """Build one little-endian msdh section for the synthetic tests."""
    total_len = header_len + len(payload)
    header = b"msdh" + struct.pack("<III", header_len, total_len, subtype)
    header += b"\x00" * (header_len - len(header))
    return header + payload


def replace_raw_payload(sec: MSDH, new_payload: bytes) -> None:
    """Заменить Raw-содержимое секции, починив фрейм msdh."""
    sec.inner_sections[0] = Raw(new_payload)
    sec.total_len = sec.header_len + len(new_payload)
    sec.end = sec.offset + sec.total_len
    header = bytearray(sec.raw)
    struct.pack_into("<I", header, 8, sec.total_len)
    sec.raw = bytes(header)
    if sec.subtype not in sec.RAW_SUBTYPES:
        sec.child = new_payload[:4]


def make_header() -> bytes:
    """Build a minimal 144-byte big-endian envelope for header tests."""
    raw = bytearray(0x90)
    raw[0x00:0x04] = b"hdfm"
    struct.pack_into(">I", raw, 0x04, 0x90)
    struct.pack_into(">I", raw, 0x08, 1234)
    struct.pack_into(">I", raw, 0x0C, 0x00430001)
    version = b"12.13.10.3"
    raw[0x10] = len(version)
    raw[0x11:0x11 + len(version)] = version
    struct.pack_into(">I", raw, 0x30, 14)
    struct.pack_into(">Q", raw, 0x34, 0x1122334455667788)
    struct.pack_into(">I", raw, 0x44, 3404)
    struct.pack_into(">I", raw, 0x48, 25)
    struct.pack_into(">I", raw, 0x4C, 629)
    struct.pack_into(">I", raw, 0x54, 314)
    struct.pack_into(">I", raw, 0x5C, 102400)
    struct.pack_into(">i", raw, 0x64, 10800)
    struct.pack_into(">I", raw, 0x70, 0xE1234567)
    # Verified static bytes (app/__init__.py): the synthetic envelope must
    # carry them or ITL.verify() rejects it.
    struct.pack_into(">I", raw, 0x3C, UNKNOWN_STATIC_4_3C)
    struct.pack_into(">I", raw, 0x40, UNKNOWN_STATIC_4_40)
    struct.pack_into(">I", raw, 0x50, UNKNOWN_STATIC_4_50)
    struct.pack_into(">I", raw, 0x6C, UNKNOWN_STATIC_4_6C)
    return bytes(raw)


def make_mfdh_block(envelope: ITLHeader, body_len: int, crypt_len: int) -> bytes:
    """Build the 144-byte little-endian mfdh block matching envelope."""
    block = bytearray(0x90)
    block[0x00:0x04] = b"mfdh"
    struct.pack_into("<I", block, 0x04, 0x90)
    struct.pack_into("<I", block, 0x08, body_len + 0x90)
    struct.pack_into(
        "<HH", block, 0x0C,
        UNKNOWN_STATIC_4_0C >> 16, UNKNOWN_STATIC_4_0C & 0xFFFF,
    )
    version = envelope.itunes_version.encode("ascii")
    block[0x10] = len(version)
    block[0x11:0x11 + len(version)] = version
    struct.pack_into("<I", block, 0x30, envelope.msdh_count)
    struct.pack_into("<Q", block, 0x34, envelope.library_pid)
    struct.pack_into("<I", block, 0x3C, UNKNOWN_STATIC_4_3C)
    struct.pack_into("<I", block, 0x40, 0x0202)
    struct.pack_into("<I", block, 0x44, envelope.track_count)
    struct.pack_into("<I", block, 0x48, envelope.playlist_count)
    struct.pack_into("<I", block, 0x4C, envelope.album_count)
    struct.pack_into("<I", block, 0x50, 0x10038)
    struct.pack_into("<I", block, 0x54, envelope.artist_count)
    struct.pack_into(
        "<I", block, 0x58, struct.unpack_from(">I", envelope.raw, 0x58)[0]
    )
    struct.pack_into("<I", block, 0x5C, crypt_len)
    struct.pack_into("<i", block, 0x64, envelope.timezone_offset_sec)
    struct.pack_into("<Q", block, 0x68, UNKNOWN_STATIC_4_6C)
    struct.pack_into("<I", block, 0x70, envelope.lib_update_timestamp)
    return bytes(block)


def make_mhoh(
    ftype: int,
    text: str | None = None,
    encoding: int = 3,
    header_len: int = 0x18,
) -> bytes:
    """Build one mhoh element. text=None leaves an opaque payload."""
    if text is None:
        payload = b"\xde\xad\xbe\xef" * 4
    else:
        data = text.encode("utf-16-le" if encoding == 1 else "utf-8")
        payload = struct.pack("<II", encoding, len(data)) + b"\x00" * 8 + data
    head = b"mhoh" + struct.pack("<III", header_len, header_len + len(payload), ftype)
    return head + b"\x00" * (header_len - len(head)) + payload


def make_mith(
    fields: dict[int, tuple[str, int]] | None = None,
    mhohs: bytes = b"",
    header_len: int = 0x2F4,
) -> bytes:
    """Build one mith record with the fixed header and mhoh children."""
    header = bytearray(header_len)
    header[0:4] = b"mith"
    struct.pack_into("<I", header, 4, header_len)
    struct.pack_into("<I", header, 8, header_len + len(mhohs))
    for offset, (fmt, value) in (fields or {}).items():
        struct.pack_into(fmt, header, offset, value)
    return bytes(header) + mhohs


def make_list_payload(records: bytes, header_len: int = 0x20) -> bytes:
    """Build the mlth/mlph child header for records."""
    head = b"mlth" + struct.pack("<II", header_len, 1)
    return head + b"\x00" * (header_len - len(head)) + records


def make_miah(
    fields: dict[int, tuple[str, int]] | None = None,
    mhohs: bytes = b"",
    header_len: int = 0x58,
) -> bytes:
    """Собрать одну запись miah с фиксированным заголовком и mhoh-потомками."""
    header = bytearray(header_len)
    header[0:4] = b"miah"
    struct.pack_into("<I", header, 4, header_len)
    struct.pack_into("<I", header, 8, header_len + len(mhohs))
    for offset, (fmt, value) in (fields or {}).items():
        struct.pack_into(fmt, header, offset, value)
    return bytes(header) + mhohs


def make_mlah_payload(
    records: bytes,
    header_len: int = 0x5C,
    count: int | None = None,
) -> bytes:
    """Собрать заголовок списка mlah для records (count — авто, если None)."""
    if count is None:
        count = 0
        off = 0
        while records[off:off + 4] == b"miah":
            count += 1
            off += struct.unpack_from("<I", records, off + 8)[0]
    head = b"mlah" + struct.pack("<II", header_len, count)
    return head + b"\x00" * (header_len - len(head)) + records


def make_synthetic_itl(track_payload: bytes | None = None) -> bytes:
    """Build a complete in-memory library: mfdh plus one fake track section."""
    envelope_bytes = bytearray(make_header())
    struct.pack_into(">I", envelope_bytes, 0x30, 2)  # mfdh + track list

    subtype = 99 if track_payload is None else 1
    if track_payload is None:
        track_payload = b"mlth" + struct.pack("<II", 0x20, 1) + bytes(range(64))

    def build_body(crypt_len: int) -> bytes:
        envelope = ITLHeader(bytes(envelope_bytes))
        body_len = (0x60 + 0x90) + (0x60 + len(track_payload))
        mfdh = make_mfdh_block(envelope, body_len, crypt_len)
        return make_msdh(16, mfdh) + make_msdh(subtype, track_payload)

    # Same fixpoint as the writer: the stored crypt_len is part of the
    # compressed stream, so iterate until the derived value settles.
    crypt_len = 0
    for _ in range(8):
        compressed = zlib.compress(build_body(crypt_len))
        derived = min(MAX_CRYPT_LEN, len(compressed)) & ~0xF
        if derived == crypt_len:
            break
        crypt_len = derived
    else:  # pragma: no cover - the writer asserts the same property
        raise AssertionError("crypt_len fixpoint did not settle")

    struct.pack_into(">I", envelope_bytes, 0x5C, crypt_len)
    struct.pack_into(">I", envelope_bytes, 0x08, 0x90 + len(compressed))

    enc = Cipher(algorithms.AES(ITL.body_key), modes.ECB()).encryptor()
    prefix = enc.update(compressed[:crypt_len]) + enc.finalize()
    return bytes(envelope_bytes) + prefix + compressed[crypt_len:]


class MSDHTests(unittest.TestCase):
    def test_parses_header_child_and_payload(self):
        payload = b"mlth" + struct.pack("<II", 12, 0)
        sec = MSDH(make_msdh(1, payload), 0)

        self.assertEqual(sec.offset, 0)
        self.assertEqual(sec.header_len, 0x60)
        self.assertEqual(sec.total_len, 0x60 + len(payload))
        self.assertEqual(sec.end, len(make_msdh(1, payload)))
        self.assertEqual(sec.subtype, 1)
        self.assertEqual(sec.kind, "mlth")
        self.assertEqual(sec.child, b"mlth")
        self.assertEqual(sec.inner_sections[0].raw, payload)
        self.assertEqual(len(sec.raw), 0x60)

    def test_offset_is_respected(self):
        # A minimal valid mhgh child: magic + 16-byte header, zero entries.
        payload = b"mhgh" + struct.pack("<III", 16, 0, 0)
        sec = MSDH(make_msdh(12, payload), 7)

        self.assertEqual(sec.offset, 7)
        self.assertEqual(sec.kind, "mhgh")
        self.assertEqual(sec.child, b"mhgh")

    def test_raw_subtypes_have_no_child(self):
        cases = ((19, b"<?xml version='1.0'?>"), (4, b"file://localhost/"))
        for subtype, payload in cases:
            with self.subTest(subtype=subtype):
                sec = MSDH(make_msdh(subtype, payload), 0)
                self.assertIsNone(sec.child)
                self.assertEqual(sec.inner_sections[0].raw, payload)

    def test_unknown_subtype_is_preserved(self):
        sec = MSDH(make_msdh(99, b"junk"), 0)

        self.assertEqual(sec.kind, "unknown_99")
        self.assertEqual(sec.inner_sections[0].raw, b"junk")

    def test_repr_formats_offsets_as_hex(self):
        sec = MSDH(make_msdh(1, b"mlth" + struct.pack("<II", 12, 0)), 0)
        text = repr(sec)

        self.assertIn("'mlth'", text)
        self.assertIn("offset=0x0", text)
        self.assertIn("header_len=0x60", text)
        self.assertIn("total_len=0x6C", text)
        self.assertIn("end=0x6C", text)

    def test_rejects_bad_magic(self):
        raw = make_msdh(1, b"")
        with self.assertRaises(AssertionError):
            MSDH(b"nope" + raw[4:], 0)

    def test_rejects_header_shorter_than_16(self):
        raw = b"msdh" + struct.pack("<III", 8, 8, 1)
        with self.assertRaises(AssertionError):
            MSDH(raw, 0)

    def test_rejects_section_past_end(self):
        raw = make_msdh(1, b"")[:-1]
        with self.assertRaises(AssertionError):
            MSDH(raw, 0)

    def test_items_parses_mith_records(self):
        mith = make_mith(
            fields={0x10: ("<I", 7)},
            mhohs=make_mhoh(2, "One"),
        )
        payload = make_list_payload(mith)
        sec = MSDH(make_msdh(1, payload), 0)

        self.assertEqual(sec.item_count, 1)
        self.assertEqual(sec.child_header_len, 0x20)
        self.assertEqual(sec.inner_sections[0].record_offsets(), [0x20])

        items = sec.inner_sections[0].items
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].fields["track_id"], 7)
        self.assertEqual(items[0].values["name"], "One")
        self.assertIs(sec.inner_sections[0].items, items)  # cached

    def test_offsets_are_empty_outside_playlist_sections(self):
        # A minimal valid mfdh child: magic + 144-byte header length field.
        payload = b"mfdh" + struct.pack("<I", 144) + b"\x00" * (0x90 - 8)
        sec = MSDH(make_msdh(16, payload), 0)

        self.assertIsNone(sec.item_count)
        self.assertEqual(sec.item_offsets(), [])

    def test_playlist_offsets_still_use_unparsed_payload(self):
        record = b"miph" + struct.pack("<II", 12, 12)
        payload = b"mlph" + struct.pack("<II", 12, 1) + record
        sec = MSDH(make_msdh(2, payload), 7)
        self.assertEqual(sec.item_offsets(), [7 + 0x60 + 12])

    def test_walkers_use_section_bytes_only(self):
        mith = make_mith(
            fields={0x10: ("<I", 5)},
            mhohs=make_mhoh(2, "Two"),
        )
        payload = make_list_payload(mith)
        raw = make_msdh(1, payload)
        sec = MSDH(raw, 7)

        # секция не держит ссылку на общие байты тела
        self.assertFalse(hasattr(sec, "_raw_data"))
        self.assertEqual(sec.raw, raw[:0x60])
        self.assertEqual(sec.inner_sections[0].raw, payload)

        # смещения обхода остаются абсолютными в расшифрованном теле
        base = 7 + 0x60
        expected = base + 0x20
        self.assertEqual(sec.inner_sections[0].record_offsets(), [0x20])
        self.assertEqual(sec.inner_sections[0].first_item.offset, expected)
        self.assertEqual(sec.inner_sections[0].first_item.end, expected + len(mith))
        item = sec.inner_sections[0].items[0]
        self.assertEqual(item.offset, expected)
        self.assertEqual(item.fields["track_id"], 5)
        self.assertEqual(item.values["name"], "Two")
        self.assertEqual(item.field_range("track_id"), (expected + 0x10, 4))
        self.assertEqual(
            item.field_range("name"),
            (expected + 0x2F4 + 0x18 + 16, len("Two")),
        )

    def test_mlah_child_is_parsed(self):
        records = make_miah(
            fields={0x0C: ("<I", 1), 0x10: ("<I", 7), 0x28: ("<B", 60)},
            mhohs=make_mhoh(300, "Album"),
        )
        sec = MSDH(make_msdh(9, make_mlah_payload(records)), 0)

        self.assertEqual(sec.kind, "mlah")
        self.assertIsInstance(sec.inner_sections[0], MLAH)
        self.assertEqual(sec.inner_sections[0].item_count, 1)
        self.assertEqual(sec.inner_sections[0].inner_sections[0].strings["album"], "Album")
        sec.verify()

    def test_verify_catches_mlah_payload_not_covering_section(self):
        records = make_miah(
            fields={0x0C: ("<I", 1), 0x10: ("<I", 7), 0x28: ("<B", 60)},
            mhohs=make_mhoh(300, "Album"),
        )
        payload = make_mlah_payload(records) + b"\x00" * 16
        sec = MSDH(make_msdh(9, payload), 0)

        with self.assertRaises(ValueError):
            sec.verify()

    def test_verify_catches_mhgh_garbage_after_entries(self):
        payload = b"mhgh" + struct.pack("<III", 16, 0, 0) + b"\x00" * 16
        sec = MSDH(make_msdh(12, payload), 0)

        with self.assertRaises(ValueError):
            sec.verify()

    def test_verify_catches_raw_length_mismatch(self):
        sec = MSDH(make_msdh(1, b"mlth" + struct.pack("<II", 12, 0)), 0)
        sec.raw = sec.raw[:-1]

        with self.assertRaises(ValueError):
            sec.verify()

    def test_items_reject_corrupted_child_magic(self):
        mhoh = make_mhoh(2, "One")
        mith = bytearray(make_mith(fields={0x10: ("<I", 7)}, mhohs=mhoh))
        # портим магию дочернего mhoh: обход остановится, verify поймает разрыв
        mith[0x2F4:0x2F4 + 4] = b"xxxx"
        payload = make_list_payload(bytes(mith))
        sec = MSDH(make_msdh(1, payload), 0)

        with self.assertRaises(ValueError):
            sec.inner_sections[0].items
        # границы записей считаются по заголовкам без разбора mith
        self.assertEqual(sec.inner_sections[0].record_offsets(), [0x20])



class MLTHTests(unittest.TestCase):
    def test_lists_both_subtypes_and_roundtrips(self):
        payload = make_list_payload(make_mith(mhohs=make_mhoh(2, "Track")))
        for subtype in (1, 13):
            sec = MSDH(make_msdh(subtype, payload), 17)
            block = sec.inner_sections[0]
            self.assertIsInstance(block, MLTH)
            self.assertEqual(block.dump, payload)
            self.assertEqual(block.items[0].offset, 17 + 0x60 + 0x20)
            sec.verify()

    def test_invalid_framing_and_count(self):
        with self.assertRaises(ValueError):
            MLTH(b"mlth" + struct.pack("<II", 100, 0))
        block = MLTH(b"mlth" + struct.pack("<II", 12, 1))
        with self.assertRaises(ValueError):
            block.verify()
        block = MLTH(b"mlth" + struct.pack("<II", 12, 0) + b"extra")
        with self.assertRaises(ValueError):
            block.verify()


class MHOHTests(unittest.TestCase):
    def test_decodes_utf8_text_element(self):
        raw = make_mhoh(2, "Hello")
        el = MHOH(raw)

        self.assertEqual(el.type, 2)
        self.assertEqual(el.name, "name")
        self.assertEqual(el.encoding, 3)
        self.assertEqual(el.value, "Hello")
        self.assertEqual(el.data_offset, 0x18 + 16)
        self.assertEqual(el.data_len, 5)
        self.assertEqual(el.payload_len, len(raw) - 0x18)

    def test_decodes_utf16_text_element(self):
        el = MHOH(make_mhoh(4, "Björk", encoding=1))

        self.assertEqual(el.value, "Björk")

    def test_unknown_type_keeps_payload_opaque(self):
        raw = make_mhoh(56, None)
        el = MHOH(raw)

        self.assertIsNone(el.name)
        self.assertIsNone(el.value)
        self.assertEqual(el.payload_offset, 0x18)
        self.assertEqual(el.payload_len, len(raw) - 0x18)

    def test_known_non_text_type_is_not_decoded(self):
        el = MHOH(make_mhoh(54, None))

        self.assertEqual(el.name, "cloud_artwork_plist")
        self.assertIsNone(el.value)

    def test_offset_is_respected(self):
        el = MHOH(make_mhoh(2, "Hi"), 7)

        self.assertEqual(el.offset, 7)
        self.assertEqual(el.data_offset, 7 + 0x18 + 16)

    def test_offset_shifts_absolute_addresses(self):
        raw = make_mhoh(2, "Hi")
        el = MHOH(raw, 0x100)

        self.assertEqual(el.offset, 0x100)
        self.assertEqual(el.end, 0x100 + len(raw))
        self.assertEqual(el.payload_offset, 0x100 + 0x18)
        self.assertEqual(el.data_offset, 0x100 + 0x18 + 16)
        self.assertEqual(el.value, "Hi")
        self.assertEqual(el.raw, raw)

    def test_verify_catches_raw_length_mismatch(self):
        el = MHOH(make_mhoh(2, "Hi"))
        el.raw = el.raw[:-1]

        with self.assertRaises(ValueError):
            el.verify()


class MITHTests(unittest.TestCase):
    def make_record(self) -> bytes:
        return make_mith(
            fields={
                0x10: ("<I", 42),
                0x2C: ("<H", 7),
                0x6C: ("<I", 80),
                0xA6: ("<B", 1),
                0x80: ("<Q", 0x1122334455667788),
            },
            mhohs=(
                make_mhoh(2, "Song")
                + make_mhoh(4, "Artist")
                + make_mhoh(56, None)
            ),
        )

    def test_parses_scalars_and_text_children(self):
        record = self.make_record()
        item = MITH(record)

        self.assertEqual(item.offset, 0)
        self.assertEqual(item.total_len, len(record))
        self.assertEqual(item.fields["track_id"], 42)
        self.assertEqual(item.fields["track_number"], 7)
        self.assertEqual(item.fields["rating"], 80)
        self.assertEqual(item.fields["content_rating"], 1)
        self.assertEqual(item.fields["artwork_key"], 0x1122334455667788)
        self.assertEqual(item.strings["name"], "Song")
        self.assertEqual(item.values["artist"], "Artist")

        self.assertEqual(len(item.inner_sections), 3)
        self.assertEqual(len(item.unknown), 1)
        mhoh_type, payload_offset, payload_len = item.unknown[0]
        self.assertEqual(mhoh_type, 56)
        self.assertGreater(payload_len, 0)
        self.assertEqual(item.end - payload_offset, payload_len)

    def test_field_range_points_at_the_bytes(self):
        record = self.make_record()
        item = MITH(record)

        self.assertEqual(item.field_range("track_id"), (0x10, 4))
        self.assertEqual(item.field_range("artwork_key"), (0x80, 8))
        rng = item.field_range("name")
        self.assertIsNotNone(rng)
        self.assertEqual(record[rng[0]:rng[0] + rng[1]], b"Song")
        self.assertIsNone(item.field_range("nope"))

    def test_offset_is_respected(self):
        item = MITH(self.make_record(), 7)

        self.assertEqual(item.offset, 7)
        self.assertEqual(item.field_range("track_id"), (7 + 0x10, 4))
        rng = item.field_range("name")
        self.assertEqual(item.values["name"], "Song")
        self.assertEqual(len(item.unknown), 1)
        self.assertEqual(
            item.unknown[0][1] - item.offset,
            0x2F4 + len(make_mhoh(2, "Song")) + len(make_mhoh(4, "Artist")) + 0x18,
        )

    def test_rejects_truncated_record(self):
        with self.assertRaises(AssertionError):
            MITH(make_mith()[:-1])

    def test_verify_catches_raw_length_mismatch(self):
        item = MITH(self.make_record())
        item.raw = item.raw[:-1]

        with self.assertRaises(ValueError):
            item.verify()

    def test_rejects_zero_length_child(self):
        record = bytearray(make_mith(mhohs=make_mhoh(2, "T")))
        struct.pack_into("<I", record, 0x2F4 + 8, 0)

        with self.assertRaises(ValueError):
            MITH(bytes(record))

    def test_rejects_child_past_record_end(self):
        mhoh = make_mhoh(2, "T")
        record = bytearray(make_mith(mhohs=mhoh))
        struct.pack_into("<I", record, 0x2F4 + 8, len(mhoh) + 16)

        with self.assertRaises(ValueError):
            MITH(bytes(record))

    def test_offset_shifts_absolute_addresses(self):
        record = self.make_record()
        item = MITH(record, 0x100)

        self.assertEqual(item.offset, 0x100)
        self.assertEqual(item.end, 0x100 + len(record))
        self.assertEqual(item.section_end, item.end)
        self.assertEqual(item.raw, record)
        self.assertEqual(item.field_range("track_id"), (0x100 + 0x10, 4))
        rng = item.field_range("name")
        self.assertEqual(
            record[rng[0] - 0x100:rng[0] - 0x100 + rng[1]], b"Song"
        )
        self.assertEqual(
            item.unknown[0][1] - item.offset,
            0x2F4
            + len(make_mhoh(2, "Song"))
            + len(make_mhoh(4, "Artist"))
            + 0x18,
        )

    def test_mac_epoch_helper(self):
        self.assertEqual(
            mac_epoch_to_dt(0), dt.datetime(1904, 1, 1)
        )
        self.assertEqual(
            mac_epoch_to_dt(2082844800), dt.datetime(1970, 1, 1)
        )


class MIAHTests(unittest.TestCase):
    def make_record(self) -> bytes:
        return make_miah(
            fields={
                0x0C: ("<I", 3),
                0x10: ("<I", 42),
                0x14: ("<Q", 0x1122334455667788),
                0x1D: ("<B", 1),
                0x20: ("<Q", 0xAABBCCDDEEFF0011),
                0x28: ("<B", 80),
                0x29: ("<B", 0x20),
            },
            mhohs=(
                make_mhoh(300, "Album")
                + make_mhoh(301, "Artist")
                + make_mhoh(302, "Album Artist")
            ),
        )

    def test_parses_scalars_and_text_children(self):
        record = self.make_record()
        item = MIAH(record)

        self.assertEqual(item.offset, 0)
        self.assertEqual(item.total_len, len(record))
        self.assertEqual(item.child_count, 3)
        self.assertEqual(item.album_id, 42)
        self.assertEqual(item.album_pid, 0x1122334455667788)
        self.assertEqual(item.compilation, 1)
        self.assertEqual(item.unknown_20, 0xAABBCCDDEEFF0011)
        self.assertEqual(item.rating, 80)
        self.assertEqual(item.rating_flag, 0x20)
        self.assertEqual(item.strings["album"], "Album")
        self.assertEqual(item.strings["artist"], "Artist")
        self.assertEqual(item.strings["album_artist"], "Album Artist")
        self.assertEqual(len(item.inner_sections), 3)
        self.assertEqual(item.unknown, [])

    def test_offset_is_respected(self):
        item = MIAH(self.make_record(), 7)

        self.assertEqual(item.offset, 7)
        self.assertEqual(item.raw_header[:4], b"miah")
        self.assertEqual(item.strings["album"], "Album")

    def test_verify_catches_child_count_mismatch(self):
        record = bytearray(self.make_record())
        struct.pack_into("<I", record, 0x0C, 2)
        item = MIAH(bytes(record))

        with self.assertRaises(ValueError):
            item.verify()

    def test_verify_catches_chain_not_covering_record(self):
        record = make_miah(
            fields={0x0C: ("<I", 1)},
            mhohs=make_mhoh(300, "Album") + b"\x00" * 4,
        )
        item = MIAH(record)

        with self.assertRaises(ValueError):
            item.verify()

    def test_non_text_child_stays_opaque(self):
        record = make_miah(
            fields={0x0C: ("<I", 1)},
            mhohs=make_mhoh(50, None),
        )
        item = MIAH(record)
        item.verify()

        self.assertEqual(item.strings, {})
        self.assertEqual(len(item.unknown), 1)
        mhoh_type, payload_offset, payload_len = item.unknown[0]
        self.assertEqual(mhoh_type, 50)
        self.assertEqual(item.end - payload_offset, payload_len)

    def test_rejects_truncated_record(self):
        with self.assertRaises(AssertionError):
            MIAH(self.make_record()[:-1])

    def test_verify_catches_raw_length_mismatch(self):
        item = MIAH(self.make_record())
        item.raw = item.raw[:-1]

        with self.assertRaises(ValueError):
            item.verify()

    def test_rejects_zero_length_child(self):
        record = bytearray(make_miah(
            fields={0x0C: ("<I", 1)}, mhohs=make_mhoh(300, "Album"),
        ))
        struct.pack_into("<I", record, 0x58 + 8, 0)

        with self.assertRaises(ValueError):
            MIAH(bytes(record))

    def test_rejects_child_past_record_end(self):
        mhoh = make_mhoh(300, "Album")
        record = bytearray(make_miah(
            fields={0x0C: ("<I", 1)}, mhohs=mhoh,
        ))
        struct.pack_into("<I", record, 0x58 + 8, len(mhoh) + 16)

        with self.assertRaises(ValueError):
            MIAH(bytes(record))

    def test_payload_reflects_edits(self):
        item = MIAH(self.make_record())
        item.rating = 100
        item.rating_flag = 0x01
        item.album_id = 43
        item.verify()

        out = item.dump

        self.assertEqual(len(out), item.total_len)
        self.assertEqual(out[0x28], 100)
        self.assertEqual(out[0x29], 0x01)
        self.assertEqual(struct.unpack_from("<I", out, 0x10)[0], 43)
        # всё, кроме пропатченных полей, — байт-в-байт из исходной записи
        self.assertEqual(out[0x2A:], item.raw[0x2A:])


class MLAHTests(unittest.TestCase):
    def make_payload(self, count: int = 1) -> bytes:
        records = b""
        for i in range(count):
            records += make_miah(
                fields={
                    0x0C: ("<I", 1),
                    0x10: ("<I", i + 1),
                    0x28: ("<B", 80),
                },
                mhohs=make_mhoh(300, f"Album {i + 1}"),
            )
        return make_mlah_payload(records)

    def test_parses_header_and_records(self):
        block = MLAH(self.make_payload(2))

        self.assertEqual(block.header_len, 0x5C)
        self.assertEqual(block.item_count, 2)
        self.assertEqual(len(block.inner_sections), 2)
        self.assertEqual(block.inner_sections[0].album_id, 1)
        self.assertEqual(block.inner_sections[1].album_id, 2)
        self.assertEqual(block.inner_sections[1].strings["album"], "Album 2")

    def test_verify_passes_on_well_formed_block(self):
        MLAH(self.make_payload(2)).verify()

    def test_verify_catches_item_count_mismatch(self):
        bad = bytearray(self.make_payload(2))
        struct.pack_into("<I", bad, 8, 3)

        with self.assertRaises(ValueError):
            MLAH(bytes(bad)).verify()

    def test_payload_roundtrips_and_reflects_edits(self):
        payload = self.make_payload(2)
        block = MLAH(payload)

        self.assertEqual(block.dump, payload)

        block.inner_sections[0].rating = 100
        out = block.dump
        self.assertEqual(len(out), len(payload))
        self.assertEqual(out[block.header_len + 0x28], 100)
        reparsed = MLAH(out)
        self.assertEqual(reparsed.inner_sections[0].rating, 100)
        self.assertEqual(reparsed.inner_sections[1].rating, 80)

    def test_rejects_bad_magic(self):
        with self.assertRaises(ValueError):
            MLAH(b"nope" + b"\x00" * 32)

    def test_rejects_short_block(self):
        with self.assertRaises(ValueError):
            MLAH(b"mlah" + b"\x00" * 4)


class MHGHTests(unittest.TestCase):
    def make_payload(self) -> bytes:
        media = r"\\host\share\iTunes".encode("utf-16-le")
        entry_511 = (
            b"mhoh" + struct.pack("<III", 0x18, 0x18 + len(media), 511)
            + b"\x00" * 8 + media
        )
        entries = make_mhoh(508, "My Library", header_len=0x18) + entry_511
        return b"mhgh" + struct.pack("<III", 16, 2, 0) + entries

    def test_parses_entries_and_decodes_strings(self):
        block = MHGH(self.make_payload())

        self.assertEqual(block.child_count, 2)
        self.assertEqual(len(block.inner_sections), 2)
        self.assertEqual(block.library_name, "My Library")
        self.assertEqual(block.media_folder, r"\\host\share\iTunes")
        block.verify()

    def test_verify_catches_child_count_mismatch(self):
        bad = bytearray(self.make_payload())
        struct.pack_into("<I", bad, 8, 3)

        with self.assertRaises(ValueError):
            MHGH(bytes(bad)).verify()

    def test_dump_roundtrips_and_drops_trailing_garbage(self):
        payload = self.make_payload()
        block = MHGH(payload)

        self.assertEqual(block.dump, payload)
        self.assertEqual(MHGH(payload + b"\x00" * 8).dump, payload)


class ITLHeaderTests(unittest.TestCase):
    def test_parses_known_fields(self):
        header = ITLHeader(make_header())

        self.assertEqual(header.itunes_version, "12.13.10.3")
        self.assertEqual(header.header_len, 0x90)
        self.assertEqual(header.lib_len, 1234)
        self.assertEqual(header.library_pid, 0x1122334455667788)
        self.assertEqual(header.msdh_count, 14)
        self.assertEqual(header.track_count, 3404)
        self.assertEqual(header.playlist_count, 25)
        self.assertEqual(header.album_count, 629)
        self.assertEqual(header.artist_count, 314)
        self.assertEqual(header.crypt_len, 102400)
        self.assertEqual(header.timezone_offset_sec, 10800)
        self.assertEqual(header.lib_update_timestamp, 0xE1234567)

    def test_to_bytes_patches_lengths_and_preserves_unknown_bytes(self):
        raw = bytearray(make_header())
        raw[0x3C] = 0xAB  # one of the still-unknown header fields
        header = ITLHeader(bytes(raw))

        out = header.to_bytes(body_len=500, crypt_len=64)

        self.assertEqual(len(out), 0x90)
        self.assertEqual(struct.unpack_from(">I", out, 0x08)[0], 0x90 + 500)
        self.assertEqual(struct.unpack_from(">I", out, 0x5C)[0], 64)
        self.assertEqual(out[0x3C], 0xAB)
        self.assertEqual(out[0x11:0x11 + 10], b"12.13.10.3")

    def test_rejects_wrong_magic(self):
        raw = bytearray(make_header())
        raw[0:4] = b"nope"
        with self.assertRaises(ValueError):
            ITLHeader(bytes(raw))

    def test_rejects_header_length_mismatch(self):
        raw = make_header()[:-1]
        with self.assertRaises(ValueError):
            ITLHeader(raw)

    def test_verify_catches_raw_length_mismatch(self):
        header = ITLHeader(make_header())
        header.raw = header.raw[:-1]

        with self.assertRaises(ValueError):
            header.verify()


class SyntheticFullProcessTests(unittest.TestCase):
    """Parse -> edit -> serialize -> reparse on a tiny in-memory library."""

    def setUp(self):
        self.lib = ITL(make_synthetic_itl())

    def test_roundtrip_preserves_body_and_lengths(self):
        out = self.lib.to_bytes()
        reparsed = ITL(out)

        self.assertEqual(reparsed.body, self.lib.body)
        self.assertEqual(len(out), reparsed.header.lib_len)
        self.assertEqual(
            reparsed.header.crypt_len,
            reparsed.inner_sections[0].inner_sections[0].crypt_len,
        )

    def test_dump_reproduces_the_decrypted_body(self):
        # After __init__ the in-memory body is the dump; decrypt the
        # compressed stream independently and require the dump to match it
        # byte-for-byte (the byte-preservation guarantee).
        reparsed = ITL(self.lib.to_bytes())

        fresh = ITL.__new__(ITL)
        fresh.header = reparsed.header
        pristine = ITL.decrypt_body(fresh, reparsed.compressed_body)

        self.assertEqual(reparsed.body, pristine)

    def test_inplace_payload_edit_is_written(self):
        track = self.lib.inner_sections[1]
        edited = b"mlth" + struct.pack("<II", 0x20, 1) + bytes(range(64, 128))
        self.assertEqual(len(edited), len(track.inner_sections[0].raw))
        replace_raw_payload(track, edited)

        reparsed = ITL(self.lib.to_bytes())

        self.assertEqual(reparsed.inner_sections[1].inner_sections[0].raw, edited)

    def test_section_resize_refreshes_length_fields(self):
        track = self.lib.inner_sections[1]
        grown = track.inner_sections[0].raw + bytes(range(200))
        replace_raw_payload(track, grown)
        # Хелпер держит фрейм согласованным: total_len и поле длины в
        # заголовке msdh следуют за новым payload.
        self.assertEqual(track.total_len, track.header_len + len(grown))
        self.assertEqual(
            struct.unpack_from("<I", track.raw, 0x08)[0], track.total_len
        )
        # The dump refreshes the derived mfdh fields before comparing
        # sizes, so verify() stays green right after the edit.
        self.lib.verify()

        out = self.lib.to_bytes()
        reparsed = ITL(out)
        mfdh = reparsed.inner_sections[0].inner_sections[0]

        self.assertEqual(reparsed.inner_sections[1].inner_sections[0].raw, grown)
        self.assertEqual(mfdh.uncompressed_len, len(reparsed.body) + 0x90)
        self.assertEqual(mfdh.crypt_len, reparsed.header.crypt_len)
        self.assertEqual(len(out), reparsed.header.lib_len)

    def test_parsed_field_edit_is_saved(self):
        # Field-level edits on a parsed child (mfdh here) must land in the
        # written file. unknown_40 is parsed but not cross-checked, so the
        # edit is legal; everything else in the block must stay put.
        mfdh = self.lib.inner_sections[0].inner_sections[0]
        assert isinstance(mfdh, MFDH)
        original = mfdh.raw
        mfdh.unknown_40 += 1

        reparsed = ITL(self.lib.to_bytes())
        saved = reparsed.inner_sections[0].inner_sections[0]
        assert isinstance(saved, MFDH)

        self.assertEqual(saved.unknown_40, mfdh.unknown_40)
        self.assertEqual(saved.dump, original.replace(
            struct.pack("<I", mfdh.unknown_40 - 1),
            struct.pack("<I", mfdh.unknown_40),
            1,
        ))

    def test_save_is_idempotent(self):
        # Two consecutive saves must produce identical bytes: the save
        # path must not drift the object state between calls.
        out1 = self.lib.to_bytes()
        out2 = self.lib.to_bytes()

        self.assertEqual(out1, out2)

    def test_desynced_frame_is_refused_on_save(self):
        # Hand-editing total_len away from the actual payload size must be
        # caught before anything gets written.
        track = self.lib.inner_sections[1]
        replace_raw_payload(track, track.inner_sections[0].raw + b"extra")
        track.total_len -= 4

        with self.assertRaises(ValueError):
            self.lib.to_bytes()

    def test_stale_crypt_len_is_rederived_on_save(self):
        # The writer derives the encrypted-prefix length from the
        # compressed size; a stale stored value must be replaced (the
        # fixpoint path) and fan out to both headers.
        self.lib.crypt_len = 0

        out = self.lib.to_bytes()
        reparsed = ITL(out)
        mfdh = reparsed.inner_sections[0].inner_sections[0]
        assert isinstance(mfdh, MFDH)

        self.assertGreater(reparsed.header.crypt_len, 0)
        self.assertEqual(reparsed.header.crypt_len, mfdh.crypt_len)
        self.assertEqual(len(out), reparsed.header.lib_len)

    def test_crypt_len_setter_fans_out_to_envelope_and_mfdh(self):
        self.lib.crypt_len = 4096

        self.assertEqual(self.lib.header.crypt_len, 4096)
        self.assertEqual(self.lib.inner_sections[0].inner_sections[0].crypt_len, 4096)

    def test_tracks_parses_mith_records(self):
        mith = make_mith(fields={0x10: ("<I", 7)}, mhohs=make_mhoh(2, "One"))
        lib = ITL(make_synthetic_itl(make_list_payload(mith)))

        tracks = lib.tracks()

        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].fields["track_id"], 7)
        self.assertEqual(tracks[0].values["name"], "One")
        self.assertEqual(lib.inner_sections[1].item_count, 1)


ITL_PATH = os.environ.get("ITL_TEST_PATH")


@unittest.skipUnless(ITL_PATH, "ITL_TEST_PATH not set")
class LiveLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = Path(ITL_PATH)
        cls.data = cls.path.read_bytes()
        cls.lib = ITL(cls.data)

    def test_header_is_consistent(self):
        header = self.lib.header

        self.assertTrue(header.itunes_version)
        self.assertGreater(header.crypt_len, 0)
        self.assertGreater(header.msdh_count, 0)
        self.assertEqual(len(self.data), header.lib_len)

    def test_sections_are_contiguous_and_cover_the_body(self):
        sections = self.lib.inner_sections

        self.assertEqual(len(sections), self.lib.header.msdh_count)
        offset = 0
        for sec in sections:
            self.assertEqual(sec.offset, offset)
            self.assertGreaterEqual(sec.header_len, 16)
            self.assertGreaterEqual(sec.total_len, sec.header_len)
            self.assertEqual(sec.end, sec.offset + sec.total_len)
            offset = sec.end
        self.assertEqual(offset, len(self.lib.body))
        joined = b"".join(s.dump for s in sections)
        self.assertEqual(joined, self.lib.body)

    def test_non_raw_sections_have_matching_child_magic(self):
        for sec in self.lib.inner_sections:
            if sec.subtype in (4, 19):
                self.assertIsNone(sec.child)
            else:
                self.assertEqual(sec.child, sec.kind.encode("ascii"))

    def test_mfdh_header_is_parsed_and_matches_envelope(self):
        first = self.lib.inner_sections[0]

        self.assertEqual(first.kind, "mfdh")
        self.assertEqual(first.inner_sections[0].itunes_version, self.lib.header.itunes_version)
        self.assertEqual(first.inner_sections[0].library_pid, self.lib.header.library_pid)
        self.assertEqual(first.inner_sections[0].track_count, self.lib.header.track_count)

    def test_mfdh_payload_roundtrips_and_reflects_edits(self):
        first = self.lib.inner_sections[0]
        mfdh = first.inner_sections[0]

        self.assertEqual(mfdh.dump, first.inner_sections[0].raw)
        self.assertEqual(len(mfdh.dump), mfdh.LEN)

        mfdh.uncompressed_len += 16
        try:
            mutated = mfdh.dump
            self.assertEqual(
                struct.unpack_from(
                    "<I", mutated, mfdh.OFF_UNCOMPRESSED_LEN
                )[0],
                mfdh.uncompressed_len,
            )
        finally:
            mfdh.uncompressed_len -= 16

    def test_mhgh_header_is_parsed(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mhgh")
        mhgh = sec.inner_sections[0]

        self.assertIsNotNone(mhgh)
        self.assertEqual(
            mhgh.header_len, struct.unpack_from("<I", sec.inner_sections[0].raw, 4)[0]
        )
        self.assertEqual(mhgh.child_count, 5)
        self.assertEqual(len(mhgh.inner_sections), mhgh.child_count)
        self.assertEqual(mhgh.media_folder, r"\\10.0.2.4\qemu\iTunes")
        self.assertTrue(mhgh.library_name)

    def test_mhgh_payload_roundtrips_and_reflects_edits(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mhgh")
        mhgh = sec.inner_sections[0]

        self.assertEqual(mhgh.dump, sec.inner_sections[0].raw)

        mhgh.unknown_0C += 1
        try:
            mutated = mhgh.dump
            self.assertEqual(
                struct.unpack_from(
                    "<I", mutated, mhgh.OFF_UNKNOWN_0C
                )[0],
                mhgh.unknown_0C,
            )
            self.assertEqual(mutated, sec.inner_sections[0].raw.replace(
                struct.pack("<I", mhgh.unknown_0C - 1),
                struct.pack("<I", mhgh.unknown_0C),
                1,
            ))
        finally:
            mhgh.unknown_0C -= 1

    def test_mlah_section_is_parsed(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mlah")
        mlah = sec.inner_sections[0]

        self.assertIsInstance(mlah, MLAH)
        self.assertEqual(len(mlah.inner_sections), mlah.item_count)
        self.assertEqual(mlah.item_count, self.lib.header.album_count)
        for rec in mlah.inner_sections:
            self.assertEqual(rec.child_count, len(rec.inner_sections))
            self.assertLessEqual(rec.rating, 100)
            self.assertIn(rec.rating_flag, (0x00, 0x01, 0x20))
            self.assertLessEqual(set(rec.strings), {"album", "artist", "album_artist"})

    def test_first_album_fields(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mlah")
        first = sec.inner_sections[0].inner_sections[0]

        self.assertEqual(first.album_id, 68)
        self.assertEqual(
            first.strings,
            {
                "album": "Very Super Famous - Single",
                "artist": "Jon Lajoie",
                "album_artist": "Jon Lajoie",
            },
        )
        self.assertEqual(first.rating, 100)
        self.assertEqual(first.rating_flag, 0x20)

    def test_mlah_payload_roundtrips_and_reflects_edits(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mlah")
        mlah = sec.inner_sections[0]

        self.assertEqual(mlah.dump, sec.inner_sections[0].raw)

        first = mlah.inner_sections[0]
        original_rating = first.rating
        first.rating = 20
        try:
            mutated = mlah.dump
            self.assertEqual(len(mutated), len(sec.inner_sections[0].raw))
            expected = bytearray(sec.inner_sections[0].raw)
            expected[first.offset + MIAH.OFF_RATING] = 20
            self.assertEqual(mutated, bytes(expected))

            out = self.lib.to_bytes()
            reparsed = ITL(out)
            saved = next(
                s for s in reparsed.inner_sections if s.kind == "mlah"
            ).inner_sections[0]
            self.assertEqual(saved.inner_sections[0].rating, 20)
        finally:
            first.rating = original_rating

    def test_tracks_link_to_albums_by_album_id(self):
        sec = next(s for s in self.lib.inner_sections if s.kind == "mlah")
        album_ids = {rec.album_id for rec in sec.inner_sections[0].inner_sections}
        tracks = self.lib.tracks()

        self.assertTrue(tracks)
        for track in tracks:
            self.assertIn(track.fields["album_id"], album_ids)

    def test_roundtrip_preserves_the_decrypted_body(self):
        out = self.lib.to_bytes()
        reparsed = ITL(out)

        self.assertEqual(reparsed.body, self.lib.body)
        self.assertEqual(len(out), reparsed.lib_len)
        self.assertEqual(
            [s.kind for s in reparsed.inner_sections],
            [s.kind for s in self.lib.inner_sections],
        )

    def test_dump_reproduces_the_decrypted_body(self):
        # After __init__ the in-memory body is the dump; decrypt the live
        # stream independently and require the dump to match it
        # byte-for-byte (the byte-preservation guarantee).
        fresh = ITL.__new__(ITL)
        fresh.header = self.lib.header
        pristine = ITL.decrypt_body(fresh, self.data[self.lib.header_len:])

        self.assertEqual(self.lib.body, pristine)

    def test_tracks_parse_out_of_the_mlth_sections(self):
        sections = [s for s in self.lib.inner_sections if s.kind == "mlth"]

        self.assertEqual(len(sections), 2)  # main list + purchased items
        expected = sum(s.item_count for s in sections)
        tracks = self.lib.tracks()
        self.assertEqual(len(tracks), expected)
        for sec in sections:
            self.assertEqual(len(sec.inner_sections[0].items), sec.inner_sections[0].item_count)
            self.assertEqual(sec.inner_sections[0].offset + sec.inner_sections[0].record_offsets()[0], sec.inner_sections[0].first_item.offset)

    def test_track_field_ranges_stay_inside_the_records(self):
        for track in self.lib.tracks()[:50]:
            self.assertGreater(track.fields["track_id"], 0)
            for spec in MITH_FIELDS:
                offset, width = track.field_range(spec.name)
                self.assertGreaterEqual(offset, track.offset)
                self.assertLessEqual(offset + width, track.end)
            self.assertIn("name", track.values)
            for element in track.inner_sections:
                self.assertGreaterEqual(element.offset, track.offset)
                self.assertLessEqual(element.end, track.end)

    def test_mhoh_text_value_matches_the_record_bytes(self):
        track = next(t for t in self.lib.tracks() if "name" in t.values)
        element = next(m for m in track.inner_sections if m.name == "name")
        codec = {1: "utf-16-le", 3: "utf-8"}[element.encoding]

        raw = self.lib.body[element.data_offset:element.data_offset + element.data_len]
        self.assertEqual(raw.decode(codec), track.values["name"])


class MLIHTests(unittest.TestCase):
    @staticmethod
    def record(children=b"", count=0):
        head = bytearray(100)
        head[:4] = b"miih"
        struct.pack_into("<III", head, 4, len(head), len(head) + len(children), count)
        head[30] = 123
        return bytes(head) + children

    @staticmethod
    def payload(records=b"", count=0):
        return b"mlih" + struct.pack("<III", 16, count, 0) + records

    def test_parsing_roundtrip_and_edits(self):
        children = make_mhoh(400, "Artist") + make_mhoh(401, "Sort") + make_mhoh(402)
        payload = self.payload(self.record(children, 3), 1)
        sec = MSDH(make_msdh(11, payload), 1000)
        block = sec.inner_sections[0]
        self.assertIsInstance(block, MLIH)
        rec = block.inner_sections[0]
        self.assertIsInstance(rec, MIIH)
        self.assertEqual(rec.strings, {"artist_name?": "Artist", "artist_string?": "Sort"})
        self.assertEqual(rec.unknown[0][0], 402)
        self.assertEqual(rec.offset, 16)
        self.assertEqual(rec.inner_sections[0].offset, 116)
        sec.verify()
        self.assertEqual(block.dump, payload)
        block.unknown_0C = 7
        self.assertEqual(struct.unpack_from('<I', block.dump, 12)[0], 7)
        self.assertEqual(block.dump[16 + 30], 123)

    def test_empty_and_invalid(self):
        MLIH(self.payload()).verify()
        for data in (b'bad!', b'xxxx' + self.payload()[4:], self.payload() + b'x'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                MLIH(data).verify()
        with self.assertRaises(ValueError):
            MLIH(self.payload(self.record(), 2)).verify()
        with self.assertRaises(ValueError):
            MLIH(self.payload(self.record(count=1), 1)).verify()
        broken = bytearray(self.record(make_mhoh(400, 'a'), 1))
        struct.pack_into('<I', broken, 108, 99999)
        with self.assertRaises(ValueError):
            MLIH(self.payload(bytes(broken), 1))

    @unittest.skipUnless(os.environ.get('ITL_TEST_PATH'), 'ITL_TEST_PATH not set')
    def test_reference_library(self):
        with open(os.environ['ITL_TEST_PATH'], 'rb') as source:
            lib = ITL(source.read())
        sec = next(s for s in lib.inner_sections if s.subtype == 11)
        block = sec.inner_sections[0]
        self.assertEqual(block.item_count, lib.header.artist_count)
        self.assertEqual(block.item_count, len(block.inner_sections))
        sec.verify()
        self.assertEqual(block.dump, block.raw)
        self.assertTrue(all(rec.child_count == len(rec.inner_sections) for rec in block.inner_sections))



class MLQHTests(unittest.TestCase):
    def test_history_header_fields(self):
        from app.sections.mlqh import MIQH, MLQH
        header = bytearray(228)
        header[:4] = b"miqh"
        struct.pack_into("<III", header, 4, 228, 228, 0)
        struct.pack_into("<Q", header, 0x24, 0x123456789ABCDEF0)
        struct.pack_into("<I", header, 0x48, 12345)
        header[0x11:0x14] = b"\x01\x02\x03"
        struct.pack_into("<II", header, 0x14, 1, 3)
        struct.pack_into("<I", header, 0x44, 0x12345678)
        struct.pack_into("<I", header, 0x4c, 1)
        header[0x58:0x5c] = b"\x05\x06\x07\x08"
        header[0x50:0x54] = b"ELIF"
        header[0x70:0x78] = b"\x11\x01\x22\x33\x44\x55\x66\x77"
        header[0x94] = 0x99
        struct.pack_into("<I", header, 0x78, 17)
        record = MIQH(bytes(header))
        self.assertEqual((record.track_pid, record.timestamp, record.source_marker, record.match_position),
                         (0x123456789ABCDEF0, 12345, b"ELIF", 17))
        self.assertEqual((record.kind_high_bytes, record.unknown_14, record.unknown_18),
                         (b"\x01\x02\x03", 1, 3))
        self.assertEqual((record.unknown_70, record.flag_71, record.unknown_72, record.unknown_74),
                         (0x11, 1, b"\x22\x33", 0x77665544))
        self.assertEqual(record.time_field, (12345 << 32) | 0x12345678)
        self.assertEqual(record.source_descriptor, (int.from_bytes(b"ELIF", "little") << 32) | 1)
        self.assertEqual(record.queue_flags, b"\x05\x06\x07\x08\x01")
        self.assertEqual(record.padding[0], 0x99)
        self.assertEqual(record.dump, bytes(header))
        block_header = bytearray(112)
        block_header[:4] = b"mlqh"
        struct.pack_into("<IIIIII", block_header, 4, 112, 0, 0, 1, 42, 0)
        block_header[24:28] = b"\x01\x02\x03\x04"
        block_header[28:32] = b"mbla"
        block_header[32] = 0xAA
        block = MLQH(bytes(block_header) + bytes(header))
        self.assertEqual((block.unknown_14, block.kind), (42, b"mbla"))
        self.assertEqual((block.flag_18, block.flag_19, block.unknown_1a, block.padding[0]),
                         (1, 2, b"\x03\x04", 0xAA))
        block.verify()
        self.assertEqual(block.dump, bytes(block_header) + bytes(header))

    def test_records_roundtrip_and_validation(self):
        from app.sections.mlqh import MLQH, MIQH
        text = 'Песня'.encode('utf-16-le')
        child = (b'mhoh' + struct.pack('<III', 24, 40 + len(text), 702)
                 + bytes(8) + struct.pack('<II', 1, len(text)) + bytes(8) + text)
        record = b'miqh' + struct.pack('<III', 16, 16 + len(child), 1) + child
        meta = b'mhoh' + struct.pack('<III', 16, 19, 700) + b'xml'
        payload = b'mlqh' + struct.pack('<IIII', 20, 0, 1, 1) + meta + record
        sec = MSDH(make_msdh(20, payload), 0)
        block = sec.inner_sections[0]
        self.assertIsInstance(block, MLQH)
        self.assertIsInstance(block.inner_sections[1], MIQH)
        self.assertIsNone(block.inner_sections[1].time_field)
        self.assertIsNone(block.inner_sections[1].source_descriptor)
        self.assertIsNone(block.inner_sections[1].queue_flags)
        self.assertEqual(block.inner_sections[1].inner_sections[0].value, 'Песня')
        self.assertEqual(block.dump, payload)
        sec.verify()
        block.item_count = 2
        with self.assertRaises(ValueError):
            sec.verify()

    def test_rejects_record_overrun(self):
        payload = b'mlqh' + struct.pack('<IIII', 20, 0, 0, 1)
        payload += b'miqh' + struct.pack('<III', 16, 100, 0)
        with self.assertRaises(ValueError):
            MSDH(make_msdh(20, payload), 0)


class PlayFilterTests(unittest.TestCase):
    def test_decodes_plist_and_nested_rules(self):
        import plistlib
        from app.sections.mlqh import parse_play_filter

        def slst(rules):
            header = b"SLst" + struct.pack(">III", 0x10001, len(rules), 0) + bytes(120)
            return header + b"".join(rules)

        def rule(field, payload):
            return struct.pack(">II", field, 1) + bytes(44) + struct.pack(">I", len(payload)) + payload

        criteria = slst([rule(0, slst([rule(77, b"abc")]))])
        text = "Песня".encode("utf-16-le")
        header = b"pfeh" + struct.pack(">I", 22 + len(text)) + bytes(12) + struct.pack("<H", 5) + text
        data = plistlib.dumps({"play-filter-info": {"header": header, "criteria": criteria}})
        result = parse_play_filter(data)["play-filter-info"]
        self.assertEqual(result["header"]["text"], "Песня")
        nested = result["criteria"]["parsed"]["rules"][0]["nested"]
        self.assertEqual(nested["rules"][0]["field"], "0x0000004D")
        self.assertEqual(nested["rules"][0]["payload_hex"], "616263")

    def test_blob_envelope_is_two_u16_values(self):
        import plistlib
        from app.sections.mlqh import parse_play_filter
        blob = b"pqfs" + b"\x12\x34\x01\x28" + bytes(8)
        result = parse_play_filter(plistlib.dumps({"header": blob}))["header"]
        self.assertEqual(result["prefix"], "1234")
        self.assertEqual(result["declared_length"], 296)
        self.assertEqual(result["hex"], blob.hex())

    def test_invalid_criteria_preserves_bytes(self):
        import plistlib
        from app.sections.mlqh import parse_play_filter
        data = b"SLst" + bytes(4)
        result = parse_play_filter(plistlib.dumps({"criteria": data}))["criteria"]
        self.assertIn("parse_error", result)
        self.assertEqual(result["hex"], data.hex())


if __name__ == "__main__":
    unittest.main()

class ExtraSectionsTests(unittest.TestCase):
    def test_lists_and_nested_records_roundtrip(self):
        from app.sections.mlph import MLPH
        from app.sections.mlsh import MLSH
        from app.sections.mlrh import MLRH
        from app.sections.stsh import STSH
        member = b'mtph' + struct.pack('<II', 28, 28) + bytes(12) + struct.pack('<I', 42)
        playlist = b'miph' + struct.pack('<II', 12, 12 + len(member)) + member
        setting = b'msph' + struct.pack('<II', 12, 12)
        reference = b'mprh' + struct.pack('<I', 24) + bytes(16)
        for cls, record in ((MLPH, playlist), (MLSH, setting), (MLRH, reference)):
            data = cls.MAGIC + struct.pack('<II', 12, 1) + record
            obj = cls(data)
            obj.verify()
            self.assertEqual(obj.dump, data)
            self.assertEqual(obj.item_count, 1)
        from app.sections.miph import MIPH
        from app.sections.mtph import MTPH
        from app.sections.msph import MSPH
        from app.sections.mprh import MPRH
        playlist_obj = MLPH(b'mlph' + struct.pack('<II', 12, 1) + playlist)
        self.assertIsInstance(playlist_obj.inner_sections[0], MIPH)
        self.assertIsInstance(playlist_obj.inner_sections[0].inner_sections[0], MTPH)
        self.assertIsInstance(MLSH(b'mlsh' + struct.pack('<II', 12, 1) + setting).inner_sections[0], MSPH)
        self.assertIsInstance(MLRH(b'mlrh' + struct.pack('<II', 12, 1) + reference).inner_sections[0], MPRH)
        self.assertEqual(MLPH(b'mlph' + struct.pack('<II', 12, 1) + playlist).inner_sections[0].inner_sections[0].track_id, 42)
        stsh = STSH(b'stsh' + struct.pack('<I', 8))
        stsh.verify()
        self.assertEqual(stsh.dump, b'stsh' + struct.pack('<I', 8))

    def test_rejects_truncated_record(self):
        from app.sections.mlrh import MLRH
        with self.assertRaises(ValueError):
            MLRH(b'mlrh' + struct.pack('<II', 12, 1) + b'mprh' + struct.pack('<I', 24))

class SectionResearchTests(unittest.TestCase):
    def test_stsh_children_and_unknown_type_roundtrip(self):
        from app.sections.stsh import STSH
        one = struct.pack('<4sIII', b'mhoh', 16, 20, 900) + b'abc!'
        other = struct.pack('<4sIII', b'mhoh', 16, 16, 999)
        data = struct.pack('<4sIII', b'stsh', 16, 0, 2) + one + other
        section = STSH(data)
        self.assertEqual(section.total_len, 0)
        self.assertEqual(section.child_count, 2)
        self.assertEqual([x.type for x in section.inner_sections], [900, 999])
        self.assertEqual(section.inner_sections[1].offset, 36)
        section.verify()
        self.assertEqual(section.dump, data)
        section.child_count = 1
        with self.assertRaises(ValueError):
            section.verify()

    def test_stsh_rejects_truncated_child(self):
        from app.sections.stsh import STSH
        data = struct.pack('<4sIII', b'stsh', 16, 0, 1) + struct.pack('<4sIII', b'mhoh', 16, 32, 901)
        with self.assertRaises(ValueError):
            STSH(data)

    def test_record_fields_and_msph_count(self):
        from app.sections.miph import MIPH
        from app.sections.mprh import MPRH
        from app.sections.msph import MSPH
        item = MIPH(struct.pack('<4sIII', b'miph', 16, 16, 5))
        self.assertEqual(item.kind, 5)
        record = MPRH(struct.pack('<4sIIIQ', b'mprh', 24, 123, 456, 0x123456789abcdef0))
        self.assertEqual((record.timestamp, record.counter, record.handler_id), (123, 456, 0x123456789abcdef0))
        metadata = struct.pack('<4sIII', b'mhoh', 16, 16, 800)
        setting = MSPH(struct.pack('<4sIII', b'msph', 16, 32, 1) + metadata)
        setting.verify()
        self.assertEqual(setting.child_count, 1)
        setting.child_count = 2
        with self.assertRaises(ValueError):
            setting.verify()

class PlaylistMetadataTests(unittest.TestCase):
    @staticmethod
    def playlist_metadata_fields(kind, data):
        from app.sections.mhoh import MHOH
        raw = struct.pack('<4sIII', b'mhoh', 16, 16 + len(data), kind) + data
        return MHOH(raw).playlist_fields

    def test_smart_info_fields_big_endian(self):
        data = bytearray(112)
        data[:4] = bytes([1, 1, 1, 3])
        struct.pack_into('>I', data, 4, 2)
        struct.pack_into('>I', data, 8, 25)
        struct.pack_into('>I', data, 16, 7)
        values = {f['label']: f for f in self.playlist_metadata_fields(102, data)}
        self.assertEqual(values['Live updating']['value'], 1)
        self.assertEqual(values['Limit']['value'], 25)
        self.assertEqual(values['Selection method (unknown)']['value'], 7)
        self.assertTrue(values['Selection method (unknown)']['unknown'])

    def test_105_entries_and_108_bounds(self):
        data = bytearray(32)
        struct.pack_into('<III', data, 8, 7, 1, 0)
        struct.pack_into('<BBHII', data, 20, 1, 2, 300, 123, 0)
        fields = self.playlist_metadata_fields(105, data)
        values = {f['label']: f for f in fields}
        self.assertEqual(values['Entry count']['value'], 1)
        self.assertEqual(values['Entry 1 · scaled value (unknown)']['value'], 300)
        self.assertEqual(values['Entry 1 · ID (unknown)']['value'], 123)
        struct.pack_into('<I', data, 12, 100000)
        self.assertEqual(sum(f['label'].endswith('ID (unknown)') for f in self.playlist_metadata_fields(105, data)), 1)
        values = self.playlist_metadata_fields(108, struct.pack('<HI', 5, 42))
        self.assertEqual([x['value'] for x in values], [5, 42])

    def test_mtph_fields(self):
        from app.sections.mtph import MTPH
        data = bytearray(84)
        struct.pack_into('<4sII', data, 0, b'mtph', 84, 84)
        struct.pack_into('<I', data, 16, 7)
        struct.pack_into('<I', data, 24, 42)
        struct.pack_into('<I', data, 32, 3)
        struct.pack_into('<Q', data, 68, 0x123456789)
        item = MTPH(bytes(data))
        self.assertEqual((item.item_id, item.track_id, item.order_index, item.item_guid), (7, 42, 3, 0x123456789))
        self.assertEqual(item.dump, data)
