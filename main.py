#!/usr/bin/env python3
"""ITL Explorer: read-only web UI for an iTunes Library.itl file.

FastAPI backend serving the envelope header, the top-level msdh
sections, the mith/mhoh track records and hex dumps of the decrypted body.
All parsing is shared with the notebook and the CLI: app.parser
decrypts the file, walks the sections and parses the track records;
the verified field map (app.__init__) drives the structure tree.

The library file is only ever read, never written. Byte offsets are
honest about their address space: the envelope header lives at real file
offsets, everything inside the body is addressed in the decrypted body
(compressed + encrypted bytes do not map 1:1 to file positions).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import plistlib
from heapq import nlargest
import re
import struct
import sys
from pathlib import Path
from xml.parsers.expat import ExpatError
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import MITH_BY_NAME, MITH_FIELDS, MHOH_TYPES
from app.utils import mac_epoch_to_dt
from app.parser import ITL

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sections.mith import MITH
from app.sections.mlth import MLTH
from app.sections.mlqh import MIQH, parse_play_filter, parse_slst
from app.sections.mhoh import MHOH

if TYPE_CHECKING:
    from app.sections.msdh import MSDH


DEFAULT_ITL = "/nvme2tb/iTunes/iTunes Library.itl"
STATIC_DIR = Path(__file__).resolve().parent / "app" / "static"

HEX_DEFAULT = 512
HEX_MAX = 8192

# Logical category of a top-level section exposed by /api/sections.
CATEGORIES = {
    "mfdh": "metadata",
    "mhgh": "metadata",
    "mlah": "metadata",
    "mlih": "metadata",
    "mlth": "tracks",
    "mlph": "playlists",
    "mlqh": "other",
    "stsh": "other",
    "mlsh": "other",
    "mlrh": "other",
    "raw_xml": "other",
    "raw_file": "other",
}

COUNT_LABELS = {
    ("mlth", 1): "tracks",
    ("mlth", 13): "purchased items",
    ("mlah", None): "albums",
    ("mlih", None): "artists",
    ("mlqh", None): "records",
    ("mlph", 2): "playlists",
    ("mlph", 14): "items",
    ("mlrh", None): "records",
}

SECTION_TITLES = {
    "mfdh": "Library Database Header",
    "mhgh": "Library Info",
    "mlah": "Albums",
    "mlih": "Artists",
    "mlqh": "Play Queue History",
    "stsh": "Cloud Sync State",
    "mlsh": "Podcast Settings",
    "mlrh": "Playlist Activity History",
    "raw_xml": "Raw XML Blob",
    "raw_file": "Raw File Blob",
}

SECTION_CONTENTS = {
    "mfdh": [
        "Global library state",
        "Embedded per-track play-state plists",
        "Library counters and timestamps",
    ],
    "mhgh": [
        "Library settings",
        "Media folder field (type 511)",
        "Library persistent id",
    ],
    "mlah": [
        "One miah record per album",
        "Album rating (+0x28) with explicit/computed flags (+0x29)",
        "Sort keys recomputed by iTunes on save",
    ],
    "mlih": ["One miih record per artist"],
    "mlth": [
        "One mith fixed header per track",
        "Per-track strings as mhoh elements",
        "Item count lives in the mlth header at +8",
    ],
    "mlph": [
        "miph playlist records",
        "Membership entries and smart-playlist criteria",
        "miph records with metadata and track references",
    ],
    "mlqh": ["Play queue history and query filter state"],
    "stsh": ["Love cache and play activity state"],
    "mlsh": ["Podcast folder settings"],
    "mlrh": ["Playlist activity records"],
    "raw_xml": ["Embedded XML payload"],
    "raw_file": ["Embedded file payload"],
}


def build_mfdh_fields(mfdh) -> list[dict]:
    """Parsed mfdh block fields with values; gaps become unknown ranges.

    The mfdh block is the little-endian mirror of the envelope header plus
    library counters. mfdh is the parsed MFDH object (see
    app/sections/mfdh.py); offsets are relative to the block start, i.e.
    the section payload. Unknown fields carry their raw values; their
    cross-checks against the envelope are asserted in MFDH.__init__.
    """

    entries = [
        ("magic", "Magic", 0x00, 4, "ASCII", "mfdh"),
        ("header_len", "Header length", 0x04, 4, "LE u32", f"{mfdh.header_len} bytes"),
        (
            "uncompressed_len",
            "Uncompressed length",
            0x08,
            4,
            "LE u32",
            f"{mfdh.uncompressed_len:,} bytes (body + 144)",
        ),
        ("unknown_0C", "Unknown 0x0C", 0x0C, 4, "LE u32", f"0x{mfdh.unknown_0C:08X}"),
        ("itunes_version_len", "iTunes version length", 0x10, 1, "u8", str(mfdh.itunes_version_len)),
        (
            "itunes_version",
            "iTunes version",
            0x11,
            0x30 - 0x11,
            "ASCII, zero-padded",
            mfdh.itunes_version,
        ),
        ("msdh_count", "msdh sections", 0x30, 4, "LE u32", str(mfdh.msdh_count)),
        ("library_pid", "Library persistent ID", 0x34, 8, "LE u64", f"0x{mfdh.library_pid:016X}"),
        ("unknown_3C", "Unknown 0x3C", 0x3C, 4, "LE u32", f"0x{mfdh.unknown_3C:08X}"),
        ("unknown_40", "Unknown 0x40", 0x40, 4, "LE u32", f"0x{mfdh.unknown_40:08X}"),
        ("track_count", "Tracks", 0x44, 4, "LE u32", str(mfdh.track_count)),
        ("playlist_count", "Playlists", 0x48, 4, "LE u32", str(mfdh.playlist_count)),
        ("album_count", "Albums", 0x4C, 4, "LE u32", str(mfdh.album_count)),
        ("unknown_50", "Unknown 0x50", 0x50, 4, "LE u32", f"0x{mfdh.unknown_50:08X}"),
        ("artist_count", "Artists", 0x54, 4, "LE u32", str(mfdh.artist_count)),
        ("unknown_58", "Unknown 0x58", 0x58, 4, "LE u32", f"0x{mfdh.unknown_58:08X}"),
        ("crypt_len", "Encrypted prefix", 0x5C, 4, "LE u32", f"{mfdh.crypt_len:,} bytes"),
        (
            "timezone_offset_sec",
            "Timezone offset",
            0x64,
            4,
            "LE i32",
            f"{mfdh.timezone_offset_sec:+d} s",
        ),
        ("unknown_68", "Unknown 0x68", 0x68, 8, "LE u64", f"0x{mfdh.unknown_68:016X}"),
        (
            "lib_update_timestamp",
            "Last update",
            0x70,
            4,
            "LE u32 (mac epoch)",
            mac_epoch_to_dt(mfdh.lib_update_timestamp).strftime("%Y-%m-%d %H:%M:%S"),
        ),
    ]
    fields = [
        {
            "name": name,
            "label": label,
            "offset": offset,
            "length": width,
            "type": typ,
            "value": value,
            "unknown": name.startswith("unknown_"),
        }
        for name, label, offset, width, typ, value in entries
    ]
    fields.sort(key=lambda field: field["offset"])
    filled: list[dict] = []
    cursor = 0
    for field in fields:
        if field["offset"] > cursor:
            filled.append(_unknown_mfdh_range(cursor, field["offset"] - cursor))
        filled.append(field)
        cursor = max(cursor, field["offset"] + field["length"])
    if cursor < mfdh.LEN:
        filled.append(_unknown_mfdh_range(cursor, mfdh.LEN - cursor))
    return filled


def _unknown_mfdh_range(offset: int, length: int) -> dict:
    return {
        "name": f"unknown_{offset:02X}",
        "label": "Unknown",
        "offset": offset,
        "length": length,
        "type": "reserved / unknown bytes",
        "value": f"0x{offset:02X}-0x{offset + length - 1:02X} · {length} B",
        "unknown": True,
    }


def build_msdh_fields(sec) -> list[dict]:
    """The 96-byte msdh wrapper that opens every top-level body section.

    Only four real fields exist (magic, header length, total length,
    subtype); bytes 0x10..0x60 are zero in every section of the reference
    library and surface as one unknown range. Offsets are relative to the
    section start, so the wrapper sits at the very beginning of the
    section's hex window.
    """

    entries = [
        ("magic", "Magic", 0x00, 4, "ASCII", "msdh"),
        ("header_len", "Header length", 0x04, 4, "LE u32", f"{sec.header_len} bytes"),
        ("total_len", "Total length", 0x08, 4, "LE u32", f"{sec.total_len:,} bytes"),
        ("subtype", "Subtype", 0x0C, 4, "LE u32", f"{sec.subtype} ({sec.kind})"),
    ]
    fields = [
        {
            "name": name,
            "label": label,
            "offset": offset,
            "length": width,
            "type": typ,
            "value": value,
            "unknown": False,
        }
        for name, label, offset, width, typ, value in entries
    ]
    fields.sort(key=lambda field: field["offset"])
    filled: list[dict] = []
    cursor = 0
    for field in fields:
        if field["offset"] > cursor:
            filled.append(_unknown_msdh_range(cursor, field["offset"] - cursor))
        filled.append(field)
        cursor = max(cursor, field["offset"] + field["length"])
    if cursor < sec.header_len:
        filled.append(_unknown_msdh_range(cursor, sec.header_len - cursor))
    return filled


def _unknown_msdh_range(offset: int, length: int) -> dict:
    return {
        "name": f"unknown_{offset:02X}",
        "label": "Unknown",
        "offset": offset,
        "length": length,
        "type": "zero padding",
        "value": f"0x{offset:02X}-0x{offset + length - 1:02X} · {length} B · all zero",
        "unknown": True,
    }

# Curated order for the tree: the template's first nodes are fixed
# fields and the mhoh strings, then everything else by offset.
CURATED = ["track_id", "name", "artist", "album", "play_count", "rating"]
MHOH_ORDER = [2, 4, 3, 5, 12, 27, 14, 8, 30, 31, 32, 11, 13]


def build_track_fields() -> list[dict]:
    entries: list[dict] = []
    seen: set[str] = set()

    def fixed(spec) -> None:
        entries.append(
            {
                "name": spec.name,
                "source": "mith",
                "offset": spec.offset,
                "width": spec.width,
                "type": spec.type,
                "note": spec.note,
            }
        )
        seen.add(spec.name)

    def text(name: str, mhoh_type: int) -> None:
        entries.append(
            {
                "name": name,
                "source": "mhoh",
                "mhoh_type": mhoh_type,
                "type": "mhoh string",
                "note": None,
            }
        )
        seen.add(name)

    # Curated entries reference either a fixed offset or an mhoh type.
    curated_text = {"name": 2, "artist": 4, "album": 3}
    for name in CURATED:
        if name in curated_text:
            text(name, curated_text[name])
        else:
            fixed(MITH_BY_NAME[name])

    for spec in sorted(MITH_FIELDS, key=lambda field: field.offset):
        if spec.name not in seen:
            fixed(spec)

    for mhoh_type in MHOH_ORDER:
        name = MHOH_TYPES.get(mhoh_type)
        if not name or name in seen:
            continue
        text(name, mhoh_type)

    return entries


TRACK_FIELDS = build_track_fields()


def section_title(kind: str, subtype: int) -> str:
    if kind == "mlth":
        return "Purchased Tracks" if subtype == 13 else "Tracks"
    if kind == "mlph":
        return "Secondary Playlists" if subtype == 14 else "Playlists"
    return SECTION_TITLES.get(kind, kind.replace("_", " ").title())


def count_label(kind: str, subtype: int) -> str:
    return (
        COUNT_LABELS.get((kind, subtype))
        or COUNT_LABELS.get((kind, None))
        or "items"
    )


def format_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 ** 3:
        return f"{n / 1024 ** 2:.1f} MB"
    return f"{n / 1024 ** 3:.2f} GB"


# Order and labels for the per-track property list.
TRACK_DISPLAY_ORDER = [
    "track_id",
    "name",
    "artist",
    "album",
    "album_artist",
    "genre",
    "composer",
    "grouping",
    "comment",
    "track_number",
    "track_count",
    "disc_number",
    "year",
    "total_time_ms",
    "size_bytes",
    "play_count",
    "play_count_dup",
    "skip_count",
    "play_date",
    "date_added",
    "rating",
    "volume_adjustment",
    "soundcheck",
    "content_rating",
    "artwork_key",
    "album_id",
    "location_uri",
    "location_path",
    "sort_name",
    "sort_album",
    "sort_artist",
]

FIELD_LABELS = {
    "track_id": "Track ID",
    "size_bytes": "Size",
    "total_time_ms": "Duration",
    "track_number": "Track number",
    "track_count": "Track count",
    "year": "Year",
    "volume_adjustment": "Volume adjustment",
    "play_count": "Play count",
    "soundcheck": "Sound Check",
    "play_count_dup": "Play count (duplicate)",
    "play_date": "Last played",
    "disc_number": "Disc number",
    "rating": "Rating",
    "date_added": "Date added",
    "skip_count": "Skip count",
    "content_rating": "Content rating",
    "artwork_key": "Persistent ID / artwork key",
    "album_id": "Album ID",
    "name": "Name",
    "artist": "Artist",
    "album": "Album",
    "album_artist": "Album artist",
    "genre": "Genre",
    "composer": "Composer",
    "grouping": "Grouping",
    "comment": "Comment",
    "sort_name": "Sort name",
    "sort_album": "Sort album",
    "sort_artist": "Sort artist",
    "location_uri": "Location (URI)",
    "location_path": "Location (path)",
}

CONTENT_RATING_BITS = {
    0x01: "store explicit",
    0x02: "clean",
    0x04: "manual explicit",
}


def track_entry(position: int, item: MITH) -> dict:
    return {
        "index": position,
        "pid": f"{item.fields['artwork_key']:016X}",
        "title": item.strings.get("name", ""),
        "artist": item.strings.get("artist", ""),
    }


def artist_mhoh_fields(child, artist_offset: int, show_payload: bool = False) -> list[dict]:
    """Поля mhoh с диапазонами относительно родительской записи miih."""
    relative = child.offset - artist_offset
    group = f"mhoh {child.type}"
    fields = []

    def add(label, value, offset, length, unknown=False):
        fields.append({"group": group, "label": label, "value": value,
                       "offset": offset, "length": length, "unknown": unknown})

    add("Magic", "mhoh", relative, 4)
    add("Header length", str(child.header_len), relative + 4, 4)
    add("Total length", str(child.total_len), relative + 8, 4)
    add("Type", str(child.type), relative + 12, 4)
    if show_payload and child.header_len >= 24:
        add("Header value +0x10 (meaning uncertain)",
            str(struct.unpack_from('<I', child.raw, 16)[0]), relative + 16, 4)
        add("Header value +0x14 (meaning uncertain)",
            str(struct.unpack_from('<I', child.raw, 20)[0]), relative + 20, 4)
        if child.header_len > 24:
            add("Unknown header bytes", f"{child.header_len - 24} B", relative + 24,
                child.header_len - 24, True)
    elif child.header_len > 16:
        add("Unknown header bytes", f"{child.header_len - 16} B", relative + 16,
            child.header_len - 16, True)
    payload = relative + child.header_len
    if child.value is not None:
        add("Encoding", str(child.encoding), payload, 4)
        add("Text byte length", str(child.data_len), payload + 4, 4)
        add("Text header bytes", "8 B", payload + 8, 8, True)
        label = {300: "Album name", 301: "Artist", 302: "Album artist", 400: "Artist name", 401: "Artist string", 702: "Search query", 703: "Matched artist and album"}.get(child.type, "Text")
        add(label, child.value, child.data_offset - artist_offset, child.data_len)
    elif child.type in (109, 402, 700, 800, 900, 901):
        try:
            plist = (parse_play_filter(child.raw[child.header_len:]) if child.type == 700
                     else plistlib.loads(child.raw[child.header_len:]))
        except (ValueError, TypeError, OverflowError, plistlib.InvalidFileException, ExpatError):
            if not show_payload:
                add("Unparsed plist payload", f"{child.payload_len} B", payload, child.payload_len, True)
        else:
            add("Decoded property list" if child.type == 700 else "Property list",
                json.dumps(plist, ensure_ascii=False, default=str),
                payload, child.payload_len)
            if isinstance(plist, dict):
                artwork = plist.get("artworkInfo")
                store = artwork.get("store") if isinstance(artwork, dict) else None
                url = store.get("url") if isinstance(store, dict) else None
                if isinstance(url, str):
                    add("Artwork URL (in plist)", url, payload, child.payload_len)
    elif child.type == 101 and show_payload:
        try:
            criteria = parse_slst(child.raw[child.header_len:])
        except ValueError:
            pass
        else:
            add("Smart Criteria · SLst", json.dumps(criteria, ensure_ascii=False), payload, child.payload_len)
    elif child.payload_len and not show_payload:
        add("Unparsed payload", f"{child.payload_len} B", payload, child.payload_len, True)
    if show_payload and child.value is None:
        for field in child.playlist_fields:
            add(field['label'], str(field['value']), payload + field['offset'], field['length'])
        raw_payload = child.raw[child.header_len:]
        if raw_payload:
            preview = raw_payload[:64].hex(' ')
            suffix = f" … ({len(raw_payload)} B; select to view bytes)" if len(raw_payload) > 64 else ""
            add("Payload · hex", preview + suffix, payload, len(raw_payload))
        else:
            add("Payload", "Empty", payload, 0)
    return fields


def overview_data(sections: list[MSDH]) -> dict:
    """Musical metadata for browsing the main list, without inspector fields."""
    tracks = []
    albums = {}
    artists = []
    for index, sec in enumerate(sections):
        if sec.kind == "mlih":
            for position, artist in enumerate(sec.inner_sections[0].inner_sections):
                artists.append({"section": f"s{index}", "index": position,
                                "title": artist.strings.get("artist_name?", "")})
        if sec.kind == "mlah":
            for album in sec.inner_sections[0].inner_sections:
                albums[str(album.album_id)] = {
                    "rating": album.rating,
                    "source": {1: "Manual", 32: "Computed"}.get(album.rating_flag),
                }
        if sec.kind != "mlth" or sec.subtype != 1:
            continue
        for position, item in enumerate(sec.inner_sections[0].items):
            fields = item.fields
            track = {**track_entry(position, item), "section": f"s{index}"}
            for name in ("album", "album_artist", "genre"):
                track[name] = item.strings.get(name, "")
            for name in ("album_id", "total_time_ms", "size_bytes", "year",
                         "disc_number", "track_number", "play_count", "skip_count", "rating"):
                track[name] = fields[name]
            for name in ("date_added", "play_date"):
                value = fields[name]
                track[name] = mac_epoch_to_dt(value).isoformat() if value else None
            tracks.append(track)
    return {"tracks": tracks, "albums": albums, "artists": artists}


def library_statistics(sections: list[MSDH]) -> dict:
    """Only the main list contributes. Purchased records can repeat its PIDs."""
    ratings = {str(score): 0 for score in range(0, 101, 20)}
    ratings["other"] = 0
    plays = unplayed = duration = 0
    ranked = []
    for index, sec in enumerate(sections):
        if sec.kind != "mlth" or sec.subtype != 1:
            continue
        for position, item in enumerate(sec.inner_sections[0].items):
            fields = item.fields
            duration += fields["total_time_ms"]
            count = fields["play_count"]
            plays += count
            if count:
                ranked.append((count, index, position, item))
            else:
                unplayed += 1
            score = str(fields["rating"])
            ratings[score if score in ratings else "other"] += 1
    return {
        "duration_ms": duration,
        "total_plays": plays,
        "never_played": unplayed,
        "ratings": ratings,
        "most_played": [
            {**track_entry(position, item), "section": f"s{index}", "plays": count}
            for count, index, position, item in nlargest(10, ranked, key=lambda row: row[0])
        ],
    }


class Explorer:
    """Parses one .itl file and serves structure-level views of it."""

    def __init__(self, path: Path):
        self.path = Path(path).expanduser()
        self.raw = self.path.read_bytes()
        self.itl = ITL(self.raw)
        self.header = self.itl.header
        self.body = self.itl.body
        self._section_payload = self._build_sections()
        self.statistics = library_statistics(self.itl.inner_sections)
        self._tracks_cache: dict[int, list[dict]] = {}

    # -- parsing helpers -------------------------------------------------

    def _first_item(self, index: int) -> int | None:
        """Offset of the first mith/miph record of a list section."""
        sec = self.itl.inner_sections[index]
        if sec.kind == "mlqh":
            records = [r for r in sec.inner_sections[0].inner_sections if isinstance(r, MIQH)]
            return sec.offset + sec.header_len + records[0].offset if records else None
        if sec.kind == "mlih":
            records = sec.inner_sections[0].inner_sections
            return sec.offset + sec.header_len + records[0].offset if records else None
        if isinstance(sec.inner_sections[0], MLTH):
            first = sec.inner_sections[0].first_item
            return first.offset if first else None
        offsets = sec.item_offsets()
        return offsets[0] if offsets else None

    def _field_range(self, index: int, name: str) -> tuple[int, int] | None:
        child = self.itl.inner_sections[index].inner_sections[0]
        first = child.first_item if isinstance(child, MLTH) else None
        if first is None:
            return None
        return first.field_range(name)

    # -- header fields ---------------------------------------------------

    def header_fields(self) -> list[dict]:
        """Envelope fields with byte ranges; uncovered gaps become unknown."""
        h = self.header
        entries = [
            ("magic", "Magic", 0x00, 4, "ASCII", "hdfm"),
            ("header_len", "Header length", 0x04, 4, "BE u32", f"{h.header_len} bytes"),
            ("lib_len", "File length", 0x08, 4, "BE u32", f"{h.lib_len:,} bytes"),
            ("lib_version", "Library version", 0x0C, 4, "BE u32", f"0x{h.lib_version:08X}"),
            ("itunes_version_len", "iTunes version length", 0x10, 1, "u8", str(h.itunes_version_len)),
            (
                "itunes_version",
                "iTunes version",
                0x11,
                0x30 - 0x11,
                "ASCII, zero-padded",
                h.itunes_version,
            ),
            ("msdh_count", "msdh sections", 0x30, 4, "BE u32", str(h.msdh_count)),
            ("library_pid", "Library persistent ID", 0x34, 8, "BE u64", f"{h.library_pid:016X}"),
            ("track_count", "Tracks", 0x44, 4, "BE u32", str(h.track_count)),
            ("playlist_count", "Playlists", 0x48, 4, "BE u32", str(h.playlist_count)),
            ("album_count", "Albums", 0x4C, 4, "BE u32", str(h.album_count)),
            ("artist_count", "Artists", 0x54, 4, "BE u32", str(h.artist_count)),
            ("crypt_len", "Encrypted prefix", 0x5C, 4, "BE u32", f"{h.crypt_len:,} bytes"),
            (
                "timezone_offset_sec",
                "Timezone offset",
                0x64,
                4,
                "BE i32",
                f"{h.timezone_offset_sec:+d} s",
            ),
            (
                "lib_update_timestamp",
                "Last update",
                0x70,
                4,
                "BE u32 (mac epoch)",
                mac_epoch_to_dt(h.lib_update_timestamp).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
            ),
        ]
        fields = [
            {
                "name": name,
                "label": label,
                "offset": offset,
                "length": width,
                "type": typ,
                "value": value,
                "unknown": False,
            }
            for name, label, offset, width, typ, value in entries
        ]

        # Mark every uncovered byte range as unknown instead of guessing.
        fields.sort(key=lambda field: field["offset"])
        filled: list[dict] = []
        cursor = 0
        for field in fields:
            if field["offset"] > cursor:
                filled.append(self._unknown_header_range(cursor, field["offset"] - cursor))
            filled.append(field)
            cursor = max(cursor, field["offset"] + field["length"])
        if cursor < h.header_len:
            filled.append(self._unknown_header_range(cursor, h.header_len - cursor))
        return filled

    @staticmethod
    def _unknown_header_range(offset: int, length: int) -> dict:
        return {
            "name": f"unknown_{offset:02X}",
            "label": "Unknown",
            "offset": offset,
            "length": length,
            "type": "reserved / unknown bytes",
            "value": f"0x{offset:02X}-0x{offset + length - 1:02X} · {length} B",
            "unknown": True,
        }

    # -- track properties ------------------------------------------------

    def track_detail(self, position: int, item: MITH) -> dict:
        unknown = [
            (kind, offset - item.offset, length)
            for kind, offset, length in item.unknown
        ]
        return {
            **track_entry(position, item),
            "offset": item.offset,
            "size": item.total_len,
            "id": item.fields["track_id"],
            "track_number": item.fields.get("track_number", 0),
            "fields": self._track_field_values(item, item.values, unknown),
        }

    def artist_detail(self, section: int, position: int) -> dict:
        sec = self.itl.inner_sections[section]
        artist = sec.inner_sections[0].inner_sections[position]
        fields = [
            {"label": "Magic", "value": "miih", "offset": 0, "length": 4},
            {"label": "Header length", "value": str(artist.header_len), "offset": 4, "length": 4},
            {"label": "Record length", "value": str(artist.total_len), "offset": 8, "length": 4},
            {"label": "Child count", "value": str(artist.child_count), "offset": 12, "length": 4},
        ]
        if artist.header_len > 16:
            fields.append({"label": "Unknown header bytes", "value": f"{artist.header_len - 16} B",
                           "offset": 16, "length": artist.header_len - 16, "unknown": True})
        for child in artist.inner_sections:
            fields.extend(artist_mhoh_fields(child, artist.offset))
        return {"index": position, "title": artist.strings.get("artist_name?", ""),
                "offset": sec.offset + sec.header_len + artist.offset,
                "size": artist.total_len, "fields": fields}

    def album_detail(self, section: int, position: int) -> dict:
        sec = self.itl.inner_sections[section]
        album = sec.inner_sections[0].inner_sections[position]
        fields = [
            {"label": "Magic", "value": "miah", "offset": 0, "length": 4},
            {"label": "Header length", "value": str(album.header_len), "offset": 4, "length": 4},
            {"label": "Record length", "value": str(album.total_len), "offset": 8, "length": 4},
            {"label": "Child count", "value": str(album.child_count), "offset": 12, "length": 4},
            {"label": "Album ID", "value": str(album.album_id), "offset": 16, "length": 4},
            {"label": "Album PID", "value": f"{album.album_pid:016X}", "offset": 20, "length": 8},
            {"label": "Compilation flag", "value": str(album.compilation), "offset": 29, "length": 1},
            {"label": "Rating", "value": str(album.rating), "offset": 40, "length": 1},
            {"label": "Rating flag", "value": str(album.rating_flag), "offset": 41, "length": 1},
        ]
        fields = [field for field in fields if field["offset"] + field["length"] <= album.header_len]
        for offset, length in ((28, 1), (30, 2), (32, 8), (42, max(0, album.header_len - 42))):
            length = min(length, max(0, album.header_len - offset))
            if length:
                fields.append({"label": f"Unknown header bytes +0x{offset:02X}", "value": f"{length} B",
                               "offset": offset, "length": length, "unknown": True})
        children = [{"index": i, "type": child.type, "offset": sec.offset + sec.header_len + child.offset,
                     "size": child.total_len, "fields": artist_mhoh_fields(child, child.offset)}
                    for i, child in enumerate(album.inner_sections)]
        return {"index": position, "title": album.strings.get("album", ""),
                "offset": sec.offset + sec.header_len + album.offset,
                "size": album.total_len, "fields": fields, "children": children}

    def playlist_detail(self, section: int, position: int) -> dict:
        sec = self.itl.inner_sections[section]
        record = sec.inner_sections[0].inner_sections[position]
        fields = [
            {"label": "Magic", "value": "miph", "offset": 0, "length": 4},
            {"label": "Header length", "value": str(record.header_len), "offset": 4, "length": 4},
            {"label": "Record length", "value": str(record.total_len), "offset": 8, "length": 4},
        ]
        for label, value, offset, length in (
            ("Kind", record.kind, 12, 4), ("Playlist PID", record.pid, 432, 8),
            ("Parent playlist PID", record.parent_pid, 520, 8),
            ("Distinguished kind", record.distinguished_kind, 0x239, 4),
        ):
            if value is not None:
                fields.append({"label": label, "value": f"{value:016X}" if length == 8 else str(value),
                               "offset": offset, "length": length})
        title = ""
        members = 0
        for child in record.inner_sections:
            if isinstance(child, MHOH):
                if child.type == 100 and child.value is not None:
                    title = child.value
                fields.extend(artist_mhoh_fields(child, record.offset, show_payload=True))
            else:
                members += 1
        fields.append({"label": "Track references", "value": str(members), "offset": None, "length": 0})
        return {"index": position, "title": title, "offset": sec.offset + sec.header_len + record.offset,
                "size": record.total_len, "fields": fields}

    def query_records(self, section: int) -> list[MIQH]:
        return [r for r in self.itl.inner_sections[section].inner_sections[0].inner_sections
                if isinstance(r, MIQH)]

    def query_detail(self, section: int, position: int) -> dict:
        sec = self.itl.inner_sections[section]
        record = self.query_records(section)[position]
        fields = [
            {"label": "Magic", "value": "miqh", "offset": 0, "length": 4},
            {"label": "Header length", "value": str(record.header_len), "offset": 4, "length": 4},
            {"label": "Record length", "value": str(record.total_len), "offset": 8, "length": 4},
            {"label": "Child count", "value": str(record.child_count), "offset": 12, "length": 4},
        ]
        import struct
        labels = {"kind": "Item kind", "handler_id": "Handler ID", "track_pid": "Matched track PID",
                  "time_low": "Time field · low 32 bits", "timestamp": "Time field · seconds since 1904",
                  "source_version": "Source descriptor · version", "source_marker": "Source descriptor · fourcc (on disk)",
                  "source_namespace": "Source descriptor · companion", "match_position": "Match position",
                  "flag_58": "Queue flag 1/5", "flag_59": "Queue flag 2/5",
                  "flag_5a": "Queue flag 3/5", "flag_5b": "Queue flag 4/5",
                  "flag_71": "Queue flag 5/5",
                  "unknown_14": "Flag +0x14 (unknown meaning)",
                  "unknown_18": "Flag +0x18 (unknown meaning)",
                  "group2": "Handler ID part 2", "group3": "ID group 3 (unknown)",
                  "group4": "ID group 4 (unknown)", "kind_high_bytes": "Kind high bytes",
                  "unknown_70": "Byte +0x70", "unknown_72": "Bytes +0x72",
                  "unknown_74": "Word +0x74", "padding": "Padding +0x94"}
        for name, off, fmt in record.FIELDS:
            value = getattr(record, name)
            if value is None:
                continue
            if isinstance(value, bytes):
                value = (value.decode("ascii", "replace") if name in ("source_marker", "source_namespace")
                         else value.hex(" "))
            elif fmt == "Q":
                value = f"0x{value:016X}"
            fields.append({"label": labels.get(name, name.replace("_", " ")), "value": str(value),
                           "offset": off, "length": struct.calcsize(fmt),
                           "unknown": name.startswith(("unknown", "id_", "flag")) or name in ("group3", "group4", "kind_high_bytes"),
                           "padding": name == "padding"})
        for child in record.inner_sections:
            fields.extend(artist_mhoh_fields(child, record.offset))
        return {"index": position, "title": record.query_text or record.match_text or "",
                "offset": sec.offset + sec.header_len + record.offset,
                "size": record.total_len, "fields": fields}

    def tracks(self, index: int) -> list[dict]:
        sec = self.itl.inner_sections[index]
        if sec.kind != "mlth":
            raise KeyError(f"section s{index} is not a track list")
        if index not in self._tracks_cache:
            self._tracks_cache[index] = [
                self.track_detail(i, item) for i, item in enumerate(sec.inner_sections[0].items)
            ]
        return self._tracks_cache[index]

    def _track_field_values(
        self,
        item: MITH,
        fields: dict,
        unknown: list[tuple[int, int, int]],
    ) -> list[dict]:
        out: list[dict] = []

        def add(label: str, value: str, rng: tuple[int, int] | None) -> None:
            out.append(
                {
                    "label": label,
                    "value": value,
                    "offset": rng[0] - item.offset if rng is not None else None,
                    "length": rng[1] if rng is not None else 0,
                }
            )

        for name in TRACK_DISPLAY_ORDER:
            if name not in fields:
                continue
            value = self._format_track_value(name, fields[name])
            if value is None:
                continue
            label = FIELD_LABELS.get(name, name)
            rng = item.field_range(name)
            if rng is not None:
                add(label, value, rng)
            else:
                add(label, value, None)

        for mhoh_type, relative, length in unknown:
            out.append(
                {
                    "label": f"Unknown mhoh (type {mhoh_type})",
                    "value": f"unparsed payload · {length} B",
                    "offset": relative,
                    "length": length,
                }
            )
        return out

    @staticmethod
    def _format_track_value(name: str, value) -> str | None:
        if name in ("play_date", "date_added"):
            if not value:
                return None
            return mac_epoch_to_dt(value).strftime("%Y-%m-%d %H:%M:%S")
        if name == "total_time_ms":
            seconds = int(value) // 1000
            return f"{seconds // 60}:{seconds % 60:02d}"
        if name == "size_bytes":
            return format_bytes(int(value))
        if name == "artwork_key":
            return f"0x{int(value):016X}"
        if name == "content_rating":
            names = [label for bit, label in CONTENT_RATING_BITS.items() if value & bit]
            suffix = " · " + ", ".join(names) if names else ""
            return f"0x{int(value):02X}{suffix}"
        if isinstance(value, str) and not value:
            return None
        return str(value)

    # -- payloads --------------------------------------------------------

    def _build_sections(self) -> list[dict]:
        out = []
        for index, sec in enumerate(self.itl.inner_sections):
            category = CATEGORIES.get(sec.kind, "other")
            item_count = None
            if sec.kind in ("mlth", "mlah", "mlih", "mlqh", "mlph", "mlsh", "mlrh"):
                item_count = sec.inner_sections[0].item_count
            elif sec.kind == "stsh":
                item_count = sec.inner_sections[0].child_count

            first_item = self._first_item(index)
            record_header_len = None
            first_record_end = None
            if first_item is not None:
                child = sec.inner_sections[0]
                if isinstance(child, MLTH):
                    record = child.first_item
                    record_header_len = record.header_len
                    record_len = record.total_len
                else:
                    record_header_len = struct.unpack_from("<I", self.body, first_item + 4)[0]
                    record_len = struct.unpack_from("<I", self.body, first_item + 8)[0]
                first_record_end = first_item - sec.offset + record_len

            fields = []
            msdh_fields = []
            for entry in build_msdh_fields(sec):
                field = dict(entry)
                field["first_offset"] = sec.offset + entry["offset"]
                field["first_length"] = entry["length"]
                msdh_fields.append(field)
            if sec.kind == "mlth":
                for entry in TRACK_FIELDS:
                    field = dict(entry)
                    rng = self._field_range(index, entry["name"])
                    if rng is not None:
                        field["first_offset"], field["first_length"] = rng
                    fields.append(field)
            elif sec.kind == "mlah":
                block = sec.inner_sections[0]
                base = sec.offset + sec.header_len
                for name, value, off in (("Magic", "mlah", 0), ("Header length", str(block.header_len), 4),
                                         ("Album count", str(block.item_count), 8),
                                         ("Unknown +0x0C", str(block.unknown_0C), 12)):
                    fields.append({"name": name, "value": value, "first_offset": base + off,
                                   "first_length": 4, "unknown": off == 12})
                if block.header_len > 16:
                    fields.append({"name": "Unknown header bytes", "value": f"{block.header_len - 16} B",
                                   "first_offset": base + 16, "first_length": block.header_len - 16, "unknown": True})
            elif sec.kind == "mlqh":
                block = sec.inner_sections[0]
                base = sec.header_len
                for name, value, off in (("Magic", "mlqh", 0), ("Header length", str(block.header_len), 4),
                                         ("Unknown +0x08", str(block.unknown_08), 8),
                                         ("Metadata count", str(block.child_count), 12),
                                         ("Record count", str(block.item_count), 16)):
                    fields.append({"name": name, "value": value, "first_offset": sec.offset + base + off, "first_length": 4})
                if block.unknown_14 is not None:
                    fields.append({"name": "Unknown +0x14", "value": str(block.unknown_14), "unknown": True,
                                   "first_offset": sec.offset + base + 20, "first_length": 4})
                for name, value, off, length in (
                    ("Flag +0x18 (unknown meaning)", block.flag_18, 24, 1),
                    ("Flag +0x19 (unknown meaning)", block.flag_19, 25, 1),
                    ("Bytes +0x1A", block.unknown_1a, 26, 2),
                ):
                    if value is not None:
                        fields.append({"name": name, "value": value.hex(" ") if isinstance(value, bytes) else str(value),
                                       "unknown": True, "first_offset": sec.offset + base + off, "first_length": length})
                if block.kind is not None:
                    fields.append({"name": "Handler kind", "value": block.kind.decode("ascii", "replace"),
                                   "first_offset": sec.offset + base + 28, "first_length": 4})
                if block.padding:
                    fields.append({"name": "Padding +0x20", "value": block.padding.hex(" "), "padding": True,
                                   "first_offset": sec.offset + base + 32, "first_length": len(block.padding)})
                for child in block.inner_sections:
                    if isinstance(child, MHOH):
                        for entry in artist_mhoh_fields(child, 0):
                            fields.append({**entry, "name": entry["label"], "first_offset": sec.offset + base + entry["offset"],
                                           "first_length": entry["length"]})
            elif sec.kind in ("mlph", "mlsh", "mlrh", "stsh"):
                block = sec.inner_sections[0]
                base = sec.offset + sec.header_len
                for name, value, off in (("Magic", sec.kind, 0), ("Header length", str(block.header_len), 4)):
                    fields.append({"name": name, "value": value, "first_offset": base + off, "first_length": 4})
                if sec.kind == "stsh":
                    if block.total_len is not None:
                        fields.append({"name": "Value +0x08 (meaning uncertain)", "value": str(block.total_len), "unknown": True, "first_offset": base + 8, "first_length": 4})
                    if block.child_count is not None:
                        fields.append({"name": "Metadata count", "value": str(block.child_count), "first_offset": base + 12, "first_length": 4})
                    for child in block.inner_sections:
                        for entry in artist_mhoh_fields(child, 0):
                            fields.append({**entry, "name": entry["label"], "first_offset": base + entry["offset"], "first_length": entry["length"]})
                else:
                    fields.append({"name": "Record count", "value": str(block.item_count), "first_offset": base + 8, "first_length": 4})
                    if block.inner_sections:
                        rec = block.inner_sections[0]
                        for name, value, off, length in (("First record magic", rec.magic.decode("ascii", "replace"), 0, 4), ("First record header length", str(rec.header_len), 4, 4)):
                            fields.append({"name": name, "value": value, "first_offset": base + rec.offset + off, "first_length": length})
                        if sec.kind == "mlph" and rec.pid is not None:
                            fields.append({"name": "First playlist PID", "value": f"{rec.pid:016X}", "first_offset": base + rec.offset + 432, "first_length": 8})
            elif sec.kind == "mfdh" and len(sec.inner_sections) > 0:
                mfdh = sec.inner_sections[0]
                for entry in build_mfdh_fields(mfdh):
                    field = dict(entry)
                    field["first_offset"] = sec.offset + sec.header_len + entry["offset"]
                    field["first_length"] = entry["length"]
                    fields.append(field)

            nested_records = []
            if sec.kind == "mlsh":
                base = sec.offset + sec.header_len
                for position, rec in enumerate(sec.inner_sections[0].inner_sections):
                    record_fields = [
                        {"label": "Magic", "value": "msph", "offset": 0, "length": 4},
                        {"label": "Header length", "value": str(rec.header_len), "offset": 4, "length": 4},
                        {"label": "Total length", "value": str(rec.total_len), "offset": 8, "length": 4},
                    ]
                    if rec.child_count is not None:
                        record_fields.append({"label": "Metadata count", "value": str(rec.child_count), "offset": 12, "length": 4})
                    if rec.header_len > 16:
                        record_fields.append({"label": "Unknown header bytes", "value": f"{rec.header_len - 16} B", "offset": 16, "length": rec.header_len - 16, "unknown": True})
                    children = [{"id": f"s{index}-ms-{position}-m-{child_index}",
                                 "type": child.type, "offset": base + child.offset,
                                 "size": child.total_len,
                                 "fields": artist_mhoh_fields(child, child.offset)}
                                for child_index, child in enumerate(rec.inner_sections)]
                    nested_records.append({"id": f"s{index}-ms-{position}", "index": position,
                                           "offset": base + rec.offset, "size": rec.total_len,
                                           "fields": record_fields, "children": children})
            elif sec.kind == "mlrh":
                base = sec.offset + sec.header_len
                for position, rec in enumerate(sec.inner_sections[0].inner_sections):
                    record_fields = [
                        {"label": "Magic", "value": "mprh", "offset": 0, "length": 4},
                        {"label": "Header length", "value": str(rec.header_len), "offset": 4, "length": 4},
                    ]
                    parsed_end = 8
                    if rec.timestamp is not None:
                        date = mac_epoch_to_dt(rec.timestamp).strftime("%Y-%m-%d %H:%M:%S")
                        record_fields.append({"label": "Timestamp (since 1904)", "value": f"{date} ({rec.timestamp})", "offset": 8, "length": 4})
                        parsed_end = 12
                    if rec.counter is not None:
                        record_fields.append({"label": "Playlist counter (meaning uncertain)", "value": str(rec.counter), "offset": 12, "length": 4})
                        parsed_end = 16
                    if rec.handler_id is not None:
                        record_fields.append({"label": "Handler ID", "value": f"0x{rec.handler_id:016X}", "offset": 16, "length": 8})
                        parsed_end = 24
                    if rec.header_len > parsed_end:
                        record_fields.append({"label": "Unknown header bytes", "value": f"{rec.header_len - parsed_end} B", "offset": parsed_end, "length": rec.header_len - parsed_end, "unknown": True})
                    nested_records.append({"id": f"s{index}-mr-{position}", "index": position,
                                           "offset": base + rec.offset, "size": rec.total_len,
                                           "fields": record_fields, "children": []})

            out.append(
                {
                    "id": f"s{index}",
                    "kind": sec.kind,
                    "subtype": sec.subtype,
                    "category": category,
                    "offset": sec.offset,
                    "end": sec.end,
                    "size": sec.total_len,
                    "header_len": sec.header_len,
                    "child_magic": (
                        sec.child.decode("ascii", "replace") if sec.child else None
                    ),
                    "item_count": item_count,
                    "count_label": (
                        count_label(sec.kind, sec.subtype)
                        if item_count is not None
                        else None
                    ),
                    "title": section_title(sec.kind, sec.subtype),
                    "contents": SECTION_CONTENTS.get(sec.kind, ["Unexplored section"]),
                    "msdh_fields": msdh_fields,
                    "first_item_offset": first_item,
                    "first_record_end": first_record_end,
                    "record_header_len": record_header_len,
                    "fields": fields,
                    "nested_records": nested_records,
                }
            )
        return out

    def sections(self) -> list[dict]:
        return self._section_payload

    def summary(self) -> dict:
        h = self.header
        mtime = dt.datetime.fromtimestamp(self.path.stat().st_mtime)
        return {
            "statistics": self.statistics,
            "file": {
                "name": self.path.name,
                "path": str(self.path),
                "size": len(self.raw),
                "mtime": mtime.strftime("%Y-%m-%d %H:%M:%S"),
            },
            "header": {
                "header_size": h.header_len,
                "lib_version": f"0x{h.lib_version:08X}",
                "itunes_version": h.itunes_version,
                "library_pid": f"{h.library_pid:016X}",
                "counts": {
                    "tracks": h.track_count,
                    "playlists": h.playlist_count,
                    "albums": h.album_count,
                    "artists": h.artist_count,
                    "sections": h.msdh_count,
                },
                "timezone_offset_sec": h.timezone_offset_sec,
                "update_timestamp": mac_epoch_to_dt(
                    h.lib_update_timestamp
                ).strftime("%Y-%m-%d %H:%M:%S"),
                "fields": self.header_fields(),
            },
            "body": {
                "compressed_size": len(self.raw) - h.header_len,
                "decrypted_size": len(self.body),
                "crypt_len": h.crypt_len,
                "logical_size": h.header_len + len(self.body),
            },
        }

    # -- hex view --------------------------------------------------------

    def _hex_range(self, node: str) -> tuple[str, int, int, MSDH | None]:
        """(space, base offset, byte length, owning section) for a node id.

        Section-scoped nodes also return their MSDH section: the hex
        bytes are sliced from the section's own bytes, so the window is
        naturally limited to the section and can never spill past it.
        """
        if node == "file":
            return "file", 0, len(self.raw), None
        if node == "header":
            return "file", 0, self.header.header_len, None
        if node == "body":
            return "body", 0, len(self.body), None

        album_match = re.fullmatch(r"s(\d+)-al-(\d+)(?:-m-(\d+))?", node)
        if album_match:
            index, position = map(int, album_match.group(1, 2))
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlah" or position >= len(sec.inner_sections[0].inner_sections):
                raise KeyError(node)
            record = sec.inner_sections[0].inner_sections[position]
            if album_match.group(3) is not None:
                child_index = int(album_match.group(3))
                if child_index >= len(record.inner_sections):
                    raise KeyError(node)
                record = record.inner_sections[child_index]
            return "body", sec.offset + sec.header_len + record.offset, record.total_len, sec

        history_match = re.fullmatch(r"s(\d+)-mr-(\d+)", node)
        if history_match:
            index, position = map(int, history_match.groups())
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlrh" or position >= len(sec.inner_sections[0].inner_sections):
                raise KeyError(node)
            record = sec.inner_sections[0].inner_sections[position]
            return "body", sec.offset + sec.header_len + record.offset, record.total_len, sec

        podcast_match = re.fullmatch(r"s(\d+)-ms-(\d+)(?:-m-(\d+))?", node)
        if podcast_match:
            index, position = map(int, podcast_match.group(1, 2))
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlsh" or position >= len(sec.inner_sections[0].inner_sections):
                raise KeyError(node)
            record = sec.inner_sections[0].inner_sections[position]
            if podcast_match.group(3) is not None:
                child_index = int(podcast_match.group(3))
                if child_index >= len(record.inner_sections):
                    raise KeyError(node)
                record = record.inner_sections[child_index]
            return "body", sec.offset + sec.header_len + record.offset, record.total_len, sec

        playlist_match = re.fullmatch(r"s(\d+)-p-(\d+)", node)
        if playlist_match:
            index, position = map(int, playlist_match.groups())
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlph" or position >= len(sec.inner_sections[0].inner_sections):
                raise KeyError(node)
            record = sec.inner_sections[0].inner_sections[position]
            return "body", sec.offset + sec.header_len + record.offset, record.total_len, sec

        query_match = re.fullmatch(r"s(\d+)-q-(\d+)", node)
        if query_match:
            index, position = map(int, query_match.groups())
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlqh":
                raise KeyError(node)
            records = self.query_records(index)
            if position >= len(records):
                raise KeyError(node)
            record = records[position]
            return "body", sec.offset + sec.header_len + record.offset, record.total_len, sec

        artist_match = re.fullmatch(r"s(\d+)-a-(\d+)", node)
        if artist_match:
            index, position = map(int, artist_match.groups())
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlih" or position >= len(sec.inner_sections[0].inner_sections):
                raise KeyError(node)
            artist = sec.inner_sections[0].inner_sections[position]
            return "body", sec.offset + sec.header_len + artist.offset, artist.total_len, sec

        track_match = re.fullmatch(r"s(\d+)-t-(\d+)", node)
        if track_match:
            index, position = int(track_match.group(1)), int(track_match.group(2))
            if index >= len(self.itl.inner_sections):
                raise KeyError(node)
            sec = self.itl.inner_sections[index]
            if sec.kind != "mlth":
                raise KeyError(node)
            items = sec.inner_sections[0].items
            if position >= len(items):
                raise KeyError(node)
            track = items[position]
            return "body", track.offset, track.total_len, sec

        match = re.fullmatch(r"s(\d+)(?:-(records|f-(.+)))?", node)
        if not match:
            raise KeyError(node)
        index = int(match.group(1))
        if index >= len(self.itl.inner_sections):
            raise KeyError(node)
        sec = self.itl.inner_sections[index]

        if match.group(2) == "records":
            item = self._first_item(index)
            if item is not None:
                child = sec.inner_sections[0]
                tlen = (child.first_item.total_len if isinstance(child, MLTH)
                        else struct.unpack_from("<I", self.body, item + 8)[0])
                return "body", item, tlen, sec
            return "body", sec.offset, sec.total_len, sec
        if match.group(3):
            rng = self._field_range(index, match.group(3))
            if rng is not None:
                return "body", rng[0], rng[1], sec
        return "body", sec.offset, sec.total_len, sec

    @staticmethod
    def _section_chunk(sec: MSDH, start: int, count: int) -> bytes:
        """Байты [start, start+count) из собственных байтов секции.

        start — абсолютный адрес в расшифрованном теле; заголовок msdh
        лежит в sec.raw, payload — в контейнере дочерней секции.
        """
        local = start - sec.offset
        parts: list[bytes] = []
        remaining = count
        if local < sec.header_len:
            n = min(remaining, sec.header_len - local)
            parts.append(sec.raw[local:local + n])
            local += n
            remaining -= n
        if remaining:
            payload = sec.inner_sections[0].raw
            p = local - sec.header_len
            parts.append(payload[p:p + remaining])
        return b"".join(parts)

    def hex_dump(self, node: str, offset: int, length: int) -> dict:
        space, base, total, section = self._hex_range(node)
        if total <= 0:
            offset = 0
        else:
            offset = min(offset, total)
        start = base + offset
        count = max(0, min(length, total - offset))
        if section is not None:
            chunk = self._section_chunk(section, start, count)
        else:
            data = self.raw if space == "file" else self.body
            chunk = data[start:start + count]
        return {
            "node": node,
            "space": space,
            "base": base,
            "total": total,
            "offset": offset,
            "start": start,
            "length": len(chunk),
            "bytes": chunk.hex(),
        }


def create_app(itl_path: str | Path = DEFAULT_ITL) -> FastAPI:
    explorer = Explorer(Path(itl_path))
    app = FastAPI(title="ITL Explorer", docs_url=None, redoc_url=None)
    app.state.explorer = explorer

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health", include_in_schema=False)
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/api/summary")
    def api_summary(request: Request) -> dict:
        return request.app.state.explorer.summary()

    @app.get("/api/overview")
    def api_overview() -> dict:
        return overview_data(explorer.itl.inner_sections)

    @app.get("/api/sections")
    def api_sections(request: Request) -> dict:
        return {"sections": request.app.state.explorer.sections()}

    def track_section(section: str) -> int:
        match = re.fullmatch(r"s(\d+)", section)
        if not match or int(match[1]) >= len(explorer.itl.inner_sections):
            raise HTTPException(status_code=404, detail=f"unknown section: {section}")
        index = int(match[1])
        if explorer.itl.inner_sections[index].kind != "mlth":
            raise HTTPException(status_code=404, detail=f"not a track section: {section}")
        return index

    @app.get("/api/tracks")
    def api_tracks(section: str = Query("s0")) -> dict:
        tracks = explorer.tracks(track_section(section))
        return {"section": section, "count": len(tracks), "tracks": tracks}

    @app.get("/api/tracks/index")
    def api_track_index(section: str) -> dict:
        items = explorer.itl.inner_sections[track_section(section)].inner_sections[0].items
        return {"section": section, "count": len(items), "tracks": [
            track_entry(i, item) for i, item in enumerate(items)
        ]}

    @app.get("/api/tracks/detail")
    def api_track_detail(section: str, index: int = Query(ge=0)) -> dict:
        items = explorer.itl.inner_sections[track_section(section)].inner_sections[0].items
        if index >= len(items):
            raise HTTPException(status_code=404, detail="unknown track")
        return explorer.track_detail(index, items[index])

    @app.get("/api/artists/detail")
    def api_artist_detail(section: str, index: int = Query(ge=0)) -> dict:
        match = re.fullmatch(r"s(\d+)", section)
        if not match or int(match[1]) >= len(explorer.itl.inner_sections):
            raise HTTPException(status_code=404, detail="unknown section")
        section_index = int(match[1])
        sec = explorer.itl.inner_sections[section_index]
        if sec.kind != "mlih" or index >= len(sec.inner_sections[0].inner_sections):
            raise HTTPException(status_code=404, detail="unknown artist")
        return explorer.artist_detail(section_index, index)

    def album_section(section: str) -> int:
        match = re.fullmatch(r"s(\d+)", section)
        if not match or int(match[1]) >= len(explorer.itl.inner_sections):
            raise HTTPException(status_code=404, detail="unknown section")
        index = int(match[1])
        if explorer.itl.inner_sections[index].kind != "mlah":
            raise HTTPException(status_code=404, detail="unknown section")
        return index

    @app.get("/api/albums/index")
    def api_album_index(section: str) -> dict:
        records = explorer.itl.inner_sections[album_section(section)].inner_sections[0].inner_sections
        return {"records": [{"index": i, "title": record.strings.get("album", ""),
                             "children": [{"index": j, "type": child.type}
                                          for j, child in enumerate(record.inner_sections)]}
                            for i, record in enumerate(records)]}

    @app.get("/api/albums/detail")
    def api_album_detail(section: str, index: int = Query(ge=0)) -> dict:
        section_index = album_section(section)
        records = explorer.itl.inner_sections[section_index].inner_sections[0].inner_sections
        if index >= len(records):
            raise HTTPException(status_code=404, detail="unknown album")
        return explorer.album_detail(section_index, index)

    def playlist_section(section: str) -> int:
        match = re.fullmatch(r"s(\d+)", section)
        if not match or int(match[1]) >= len(explorer.itl.inner_sections):
            raise HTTPException(status_code=404, detail="unknown section")
        index = int(match[1])
        if explorer.itl.inner_sections[index].kind != "mlph":
            raise HTTPException(status_code=404, detail="unknown section")
        return index

    @app.get("/api/playlists/index")
    def api_playlist_index(section: str) -> dict:
        sec = explorer.itl.inner_sections[playlist_section(section)]
        records = []
        for i, record in enumerate(sec.inner_sections[0].inner_sections):
            title = next((child.value for child in record.inner_sections
                          if isinstance(child, MHOH) and child.type == 100 and child.value is not None), "")
            records.append({"index": i, "title": title})
        return {"records": records}

    @app.get("/api/playlists/detail")
    def api_playlist_detail(section: str, index: int = Query(ge=0)) -> dict:
        section_index = playlist_section(section)
        records = explorer.itl.inner_sections[section_index].inner_sections[0].inner_sections
        if index >= len(records):
            raise HTTPException(status_code=404, detail="unknown playlist")
        return explorer.playlist_detail(section_index, index)

    def query_section(section: str) -> int:
        match = re.fullmatch(r"s(\d+)", section)
        if not match or int(match[1]) >= len(explorer.itl.inner_sections):
            raise HTTPException(status_code=404, detail="unknown section")
        index = int(match[1])
        if explorer.itl.inner_sections[index].kind != "mlqh":
            raise HTTPException(status_code=404, detail="unknown section")
        return index

    @app.get("/api/mlqh/index")
    def api_mlqh_index(section: str) -> dict:
        records = explorer.query_records(query_section(section))
        return {"records": [{"index": i, "title": r.query_text or r.match_text or ""} for i, r in enumerate(records)]}

    @app.get("/api/mlqh/detail")
    def api_mlqh_detail(section: str, index: int = Query(ge=0)) -> dict:
        section_index = query_section(section)
        if index >= len(explorer.query_records(section_index)):
            raise HTTPException(status_code=404, detail="unknown record")
        return explorer.query_detail(section_index, index)

    @app.get("/api/hex")
    def api_hex(
        request: Request,
        node: str = Query("header"),
        offset: int = Query(0, ge=0),
        length: int = Query(HEX_DEFAULT, ge=1, le=HEX_MAX),
    ) -> dict:
        try:
            return request.app.state.explorer.hex_dump(node, offset, length)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"unknown node: {node}") from exc

    app.mount("/app/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Read-only web UI for an iTunes Library.itl file",
    )
    parser.add_argument(
        "--itl",
        default=DEFAULT_ITL,
        help=f"path to 'iTunes Library.itl' (default: {DEFAULT_ITL})",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    try:
        app = create_app(args.itl)
    except FileNotFoundError:
        raise SystemExit(f"library not found: {args.itl}")
    except (ValueError, AssertionError) as exc:
        raise SystemExit(f"cannot parse {args.itl}: {exc}")

    import uvicorn

    print(f"ITL Explorer: http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
