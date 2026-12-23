"""Read-only web interface for an iTunes Library.itl file (see main.py)."""
from typing import NamedTuple

class MithField(NamedTuple):
    """One mith fixed-header field.

    fmt is the little-endian struct format used to read the value,
    width its byte size and type the human-readable label shown by
    the UI. The notes are the verified semantics; the whole map was
    cross-checked against the XML export (or the file-side tag where XML
    has no field — Sound Check) on the live library, see docs/PARSER.md §2.
    """

    name: str
    offset: int
    fmt: str
    width: int
    type: str
    note: str


# mith fixed-header fields, in offset order. VERIFIED against
# iTunes Library.xml exactly, except 0x58 (Sound Check): XML does not
# export it, so it was cross-checked against the iTunNORM tag inside the
# audio files (docs/FUNDAMENTALS.md §5). 0x80 is 8 bytes LE and doubles as
# the track Persistent ID (docs/FUNDAMENTALS.md §7); 0xA6 is the content
# rating byte, not a u32.
MITH_FIELDS = (
    MithField("track_id", 0x10, "<I", 4, "u32",
              "Numeric id; iTunes renumbers it on re-save, not stable."),
    MithField("size_bytes", 0x24, "<I", 4, "u32",
              "Track file size in bytes."),
    MithField("total_time_ms", 0x28, "<I", 4, "u32",
              "Duration in milliseconds."),
    MithField("track_number", 0x2C, "<H", 2, "u16",
              "1-based track number."),
    MithField("track_count", 0x30, "<H", 2, "u16",
              "Total tracks on the album."),
    MithField("year", 0x34, "<H", 2, "u16",
              "Release year."),
    MithField("volume_adjustment", 0x40, "<i", 4, "i32",
              "Raw .itl value, not percent."),
    MithField("play_count", 0x4C, "<I", 4, "u32",
              "Number of plays."),
    MithField("soundcheck", 0x58, "<i", 4, "i32",
              "Sound Check gain; 0 = unanalyzed; never exported to XML."),
    MithField("play_count_dup", 0x60, "<I", 4, "u32",
              "Always equals play_count (verified)."),
    MithField("play_date", 0x64, "<I", 4, "u32 (mac epoch)",
              "Seconds since 1904-01-01, local wall clock; no TZ stored."),
    MithField("disc_number", 0x68, "<H", 2, "u16",
              "1-based disc number."),
    MithField("rating", 0x6C, "<I", 4, "u32 (0-100)",
              "0-100; XML fills the album rating down into 0-rated tracks."),
    MithField("date_added", 0x78, "<I", 4, "u32 (mac epoch)",
              "Seconds since 1904-01-01, local wall clock; no TZ stored."),
    MithField("artwork_key", 0x80, "<Q", 8, "u64 (LE)",
              "Same 8 bytes as the track Persistent ID; .itc2 cache key."),
    MithField("content_rating", 0xA6, "<B", 1, "u8 (flags)",
              "0x01 store explicit, 0x02 clean, 0x04 manual explicit."),
    MithField("skip_count", 0xD8, "<I", 4, "u32",
              "Number of skips."),
    MithField("album_id", 0xDC, "<I", 4, "u32",
              "Ссылка на альбом: совпадает с miah @0x10 (VERIFIED)."),
)
MITH_BY_NAME = {field.name: field for field in MITH_FIELDS}

# mhoh field types seen in track items (iTunes 12.13). The trailing "?"
# marks hypotheses that have not been cross-checked yet.
MHOH_TYPES = {
    2: "name",
    3: "album",
    4: "artist",
    5: "genre",
    6: "sort_name?",
    8: "comment",             # VERIFIED 2026-11-26 (iTunes drops it on tag rewrite)
    11: "location_uri",       # enc 2 = ASCII
    12: "composer",
    13: "location_path",      # enc 3 = UTF-8, UNC form
    14: "grouping",           # VERIFIED 2026-11-26 (three-way vs XML)
    27: "album_artist",
    30: "sort_name",
    31: "sort_album",
    32: "sort_artist",
    54: "cloud_artwork_plist",
    60: "owner_name?",        # hypothesis: library owner / account display name
    100: "playlist_name",      # VERIFIED: XML Name, re-results.md
    106: "playlist_description",  # писатель и XML-mapper, re-results.md
    # Строки записи альбома (miah): mhoh с 24-байтовыми заголовками.
    300: "album",
    301: "artist",
    302: "album_artist",
    # Наблюдаемые строки записи артиста (семантика уточняется).
    400: "artist_name?",
    401: "artist_string?",
    # Запись mhgh (24-байтовый заголовок): имя библиотеки (гипотеза).
    508: "library_name?",
    702: "query_text",
    703: "match_text",
}

# mhoh types whose payload follows the known encoding/length/text layout
# (docs/FUNDAMENTALS.md §6). Everything else — 54 (cloud artwork plist), 56 (raw
# plist blob), 60 — is an opaque payload and must not be decoded with the
# string layout: there the length field is not a character count, and
# trusting it can read gigabytes past the record (the type-56 leak fixed
# 2026-12-08).
TEXT_MHOH_TYPES = frozenset(
    {2, 3, 4, 5, 8, 11, 12, 13, 14, 27, 30, 31, 32, 100, 106, 300, 301, 302, 400, 401, 508, 702, 703}
)

TEXT_ENCODINGS = {1: "utf-16-le", 3: "utf-8"}

# Envelope-header constants for the reference library (iTunes 12.13.10.3).
# Verified 2026-12-10 against the live file and 29 snapshots. The header is
# big-endian and fixed at 144 bytes; dynamic fields (file length, item
# counts, timestamps) are parsed from the file instead. Fields whose meaning
# is unverified follow the UNKNOWN_STATIC_<length>_<offset> convention
# (length in bytes, offset in hex).
HEADER_SIZE = 144                  # u32 @ 0x04
UNKNOWN_STATIC_4_0C = 0x00430001   # parsed as ITLHeader.lib_version
ITUNES_VERSION = "12.13.10.3"      # u8 length @ 0x10, ASCII @ 0x11
LIBRARY_PID = 0x4DF55DAB7C856A78   # u64 @ 0x34
UNKNOWN_STATIC_4_3C = 111          # u32 @ 0x3C
UNKNOWN_STATIC_4_40 = 0x02020001   # u32 @ 0x40
UNKNOWN_STATIC_4_50 = 0x00380100   # u32 @ 0x50
UNKNOWN_STATIC_4_58 = 577          # u32 @ 0x58; varies with library content
MAX_CRYPT_LEN = 102400             # u32 @ 0x5C
TIMEZONE_OFFSET_SEC = 10800        # i32 @ 0x64; library machine TZ
UNKNOWN_STATIC_4_6C = 0x1A32D185   # u32 @ 0x6C; 0x68..0x6B is zero

# Seconds between the .itl Mac epoch (1904-01-01) and the Unix epoch.
MAC_EPOCH_OFFSET = 2082844800
