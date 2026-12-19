import struct

from typing import TYPE_CHECKING

from app import (
    HEADER_SIZE,
    UNKNOWN_STATIC_4_3C,
    UNKNOWN_STATIC_4_6C,
    UNKNOWN_STATIC_4_0C,
)
from app.sections.base import BaseSection

if TYPE_CHECKING:
    # Annotations only; a runtime import would cycle (parser imports mfdh).
    from app.parser import ITLHeader


class MFDH(BaseSection):
    """The fixed 144-byte header that opens the mfdh section.

    Little-endian, unlike the envelope header. The two layouts mirror each
    other, so every field duplicated from the envelope is cross-checked
    against the parsed ITLHeader in verify. Offsets are relative to
    the start of the mfdh payload.
    """

    MAGIC = b"mfdh"
    LEN = HEADER_SIZE

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_UNCOMPRESSED_LEN = 0x08
    OFF_UNKNOWN_0C = 0x0C
    OFF_ITUNES_VERSION_LEN = 0x10
    OFF_ITUNES_VERSION = 0x11
    OFF_MSDH_COUNT = 0x30
    OFF_LIBRARY_PID = 0x34
    OFF_UNKNOWN_3C = 0x3C
    OFF_UNKNOWN_40 = 0x40
    OFF_TRACK_COUNT = 0x44
    OFF_PLAYLIST_COUNT = 0x48
    OFF_ALBUM_COUNT = 0x4C
    OFF_UNKNOWN_50 = 0x50
    OFF_ARTIST_COUNT = 0x54
    OFF_UNKNOWN_58 = 0x58
    OFF_CRYPT_LEN = 0x5C
    OFF_TIMEZONE = 0x64
    OFF_UNKNOWN_68 = 0x68
    OFF_LIB_UPDATE_TIMESTAMP = 0x70

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < self.LEN:
            raise ValueError(f"mfdh block too short: {len(raw_data)} bytes")
        self._raw = bytes(raw_data[:self.LEN])

        if self._raw[self.OFF_MAGIC:self.OFF_MAGIC + 4] != self.MAGIC:
            raise ValueError(f"not an mfdh block: {self._raw[:4]!r}")

        self.header_len = struct.unpack_from("<I", self._raw, self.OFF_HEADER_LEN)[0]
        if self.header_len != self.LEN:
            raise ValueError(
                f"mfdh header length {self.header_len} != {self.LEN}"
            )

        self.uncompressed_len = struct.unpack_from(
            "<I", self._raw, self.OFF_UNCOMPRESSED_LEN
        )[0]
        self.unknown_0C = struct.unpack_from("<I", self._raw, self.OFF_UNKNOWN_0C)[0]

        self.itunes_version_len = self._raw[self.OFF_ITUNES_VERSION_LEN]
        version_end = self.OFF_ITUNES_VERSION + self.itunes_version_len
        self.itunes_version = (
            self._raw[self.OFF_ITUNES_VERSION:version_end]
            .decode("ascii", "replace")
            .rstrip("\x00")
        )

        self.msdh_count = struct.unpack_from("<I", self._raw, self.OFF_MSDH_COUNT)[0]
        self.library_pid = struct.unpack_from("<Q", self._raw, self.OFF_LIBRARY_PID)[0]
        self.unknown_3C = struct.unpack_from("<I", self._raw, self.OFF_UNKNOWN_3C)[0]
        self.unknown_40 = struct.unpack_from("<I", self._raw, self.OFF_UNKNOWN_40)[0]
        self.track_count = struct.unpack_from("<I", self._raw, self.OFF_TRACK_COUNT)[0]
        self.playlist_count = struct.unpack_from(
            "<I", self._raw, self.OFF_PLAYLIST_COUNT
        )[0]
        self.album_count = struct.unpack_from("<I", self._raw, self.OFF_ALBUM_COUNT)[0]
        self.unknown_50 = struct.unpack_from("<I", self._raw, self.OFF_UNKNOWN_50)[0]
        self.artist_count = struct.unpack_from("<I", self._raw, self.OFF_ARTIST_COUNT)[0]
        self.unknown_58 = struct.unpack_from("<I", self._raw, self.OFF_UNKNOWN_58)[0]
        self.crypt_len = struct.unpack_from("<I", self._raw, self.OFF_CRYPT_LEN)[0]
        self.timezone_offset_sec = struct.unpack_from(
            "<i", self._raw, self.OFF_TIMEZONE
        )[0]
        self.unknown_68 = struct.unpack_from("<Q", self._raw, self.OFF_UNKNOWN_68)[0]
        self.lib_update_timestamp = struct.unpack_from(
            "<I", self._raw, self.OFF_LIB_UPDATE_TIMESTAMP
        )[0]

    def verify(self, envelope: "ITLHeader", body_len: int) -> None:
        """Cross-check the block against the envelope and the body length.

        The fields duplicated between the mfdh block and the envelope
        header must agree, the uncompressed length must include the
        envelope, the stored raw header must match header_len, and the
        serialized payload must stay at the fixed
        LEN. Raises ValueError on the first mismatch.
        """
        if len(self.raw) != self.header_len:
            raise ValueError(
                f"mfdh raw header {len(self.raw)} bytes != "
                f"header_len {self.header_len}"
            )
        if len(self.dump) != self.LEN:
            raise ValueError(
                f"mfdh payload serialized to {len(self.dump)} != {self.LEN}"
            )

        if self.uncompressed_len != body_len + HEADER_SIZE:
            raise ValueError(
                f"mfdh uncompressed length {self.uncompressed_len} != "
                f"body length {body_len} + {HEADER_SIZE}"
            )

        for name, actual, expected in (
            ("itunes_version", self.itunes_version, envelope.itunes_version),
            ("msdh_count", self.msdh_count, envelope.msdh_count),
            ("library_pid", self.library_pid, envelope.library_pid),
            ("track_count", self.track_count, envelope.track_count),
            ("playlist_count", self.playlist_count, envelope.playlist_count),
            ("album_count", self.album_count, envelope.album_count),
            ("artist_count", self.artist_count, envelope.artist_count),
            ("crypt_len", self.crypt_len, envelope.crypt_len),
            ("timezone_offset_sec", self.timezone_offset_sec,
             envelope.timezone_offset_sec),
            ("lib_update_timestamp", self.lib_update_timestamp,
             envelope.lib_update_timestamp),
        ):
            if actual != expected:
                raise ValueError(
                    f"mfdh {name}={actual!r} != envelope {expected!r}"
                )

        # Unknown fields that matched verified envelope constants: 0x3C,
        # and the 8-byte 0x68 (numerically equal to the envelope field at
        # 0x6C). 0x0C matches the envelope field only as two 16-bit words:
        # the headers use opposite endianness, so the u32 readings differ.
        if self.unknown_3C != UNKNOWN_STATIC_4_3C:
            raise ValueError(
                f"mfdh unknown_3C=0x{self.unknown_3C:08X} != "
                f"0x{UNKNOWN_STATIC_4_3C:08X}"
            )
        if self.unknown_68 != UNKNOWN_STATIC_4_6C:
            raise ValueError(
                f"mfdh unknown_68=0x{self.unknown_68:016X} != "
                f"0x{UNKNOWN_STATIC_4_6C:016X}"
            )
        words = struct.unpack_from("<HH", self.raw, self.OFF_UNKNOWN_0C)
        if words != (UNKNOWN_STATIC_4_0C >> 16, UNKNOWN_STATIC_4_0C & 0xFFFF):
            raise ValueError(
                f"mfdh unknown_0C words 0x{words[0]:04X}/0x{words[1]:04X} "
                f"!= 0x{UNKNOWN_STATIC_4_0C:08X} split"
            )

        # 0x58 matches the envelope field, but it tracks library content
        # (UNKNOWN_STATIC_4_58 is its current value, not an invariant).
        env_unknown_58 = int.from_bytes(
            envelope.raw[self.OFF_UNKNOWN_58:self.OFF_UNKNOWN_58 + 4], "big"
        )
        if self.unknown_58 != env_unknown_58:
            raise ValueError(
                f"mfdh unknown_58={self.unknown_58} != envelope {env_unknown_58}"
            )

        # 0x40 and 0x50 do not fully match the envelope constants: only
        # their first 16-bit word agrees (0x0202 and 0x0038), so they are
        # parsed but not verified.

    @property
    def dump(self) -> bytes:
        """Serialize the block, patching known fields.

        Unknown bytes are copied from self._raw; every field parsed in
        __init__ is re-packed little-endian from its current attribute
        value, so edits (e.g. uncompressed_len) are reflected on write.
        """
        out = bytearray(self._raw)
        out[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC

        struct.pack_into("<I", out, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into(
            "<I", out, self.OFF_UNCOMPRESSED_LEN, self.uncompressed_len
        )
        struct.pack_into("<I", out, self.OFF_UNKNOWN_0C, self.unknown_0C)

        version = self.itunes_version.encode("ascii")
        self.itunes_version_len = len(version)
        out[self.OFF_ITUNES_VERSION_LEN] = self.itunes_version_len
        out[self.OFF_ITUNES_VERSION:self.OFF_MSDH_COUNT] = b"\x00" * (
            self.OFF_MSDH_COUNT - self.OFF_ITUNES_VERSION
        )
        out[self.OFF_ITUNES_VERSION:self.OFF_ITUNES_VERSION + len(version)] = version

        struct.pack_into("<I", out, self.OFF_MSDH_COUNT, self.msdh_count)
        struct.pack_into("<Q", out, self.OFF_LIBRARY_PID, self.library_pid)
        struct.pack_into("<I", out, self.OFF_UNKNOWN_3C, self.unknown_3C)
        struct.pack_into("<I", out, self.OFF_UNKNOWN_40, self.unknown_40)
        struct.pack_into("<I", out, self.OFF_TRACK_COUNT, self.track_count)
        struct.pack_into("<I", out, self.OFF_PLAYLIST_COUNT, self.playlist_count)
        struct.pack_into("<I", out, self.OFF_ALBUM_COUNT, self.album_count)
        struct.pack_into("<I", out, self.OFF_UNKNOWN_50, self.unknown_50)
        struct.pack_into("<I", out, self.OFF_ARTIST_COUNT, self.artist_count)
        struct.pack_into("<I", out, self.OFF_UNKNOWN_58, self.unknown_58)
        struct.pack_into("<I", out, self.OFF_CRYPT_LEN, self.crypt_len)
        struct.pack_into("<i", out, self.OFF_TIMEZONE, self.timezone_offset_sec)
        struct.pack_into("<Q", out, self.OFF_UNKNOWN_68, self.unknown_68)
        struct.pack_into(
            "<I", out, self.OFF_LIB_UPDATE_TIMESTAMP, self.lib_update_timestamp
        )
        return bytes(out)

    def __repr__(self):
        return (
            "MFDH("
            f"itunes_version={self.itunes_version!r}, "
            f"library_pid=0x{self.library_pid:016X}, "
            f"sections={self.msdh_count}, "
            f"tracks={self.track_count}, "
            f"playlists={self.playlist_count}, "
            f"albums={self.album_count}, "
            f"artists={self.artist_count}, "
            f"tz_offset={self.timezone_offset_sec:+d}s, "
            f"updated={self.lib_update_timestamp}"
            ")"
        )
