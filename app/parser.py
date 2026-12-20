"""ITL envelope, msdh sections and mith/mhoh track records.

Shared by ilt reconstruct.ipynb (the exploratory front end),
tests/test_parser.py, the read-only web UI (app/) and
the CLI tools in tools/. The parser is layered: the 144-byte envelope
header is big-endian, the decrypted body is a sequence of little-endian
msdh sections walked by their own total_len, and each section
payload is interpreted by subtype. mlth sections carry mith track records;
each mith holds scalar fields in its fixed header and a chain of mhoh
elements (the string fields). Unknown subtypes and raw payloads are
preserved verbatim, which keeps the decrypted body byte-identical across a
read/write cycle.

All offsets exposed by the record classes are absolute offsets into the
decrypted body; offset on a record and the field ranges returned by
MITH.field_range use the same address space as MSDH.offset.

Format notes and verified offsets: docs/FUNDAMENTALS.md (field maps:
docs/PARSER.md §2). Structure diagrams: docs/DIAGRAM_PHYSICAL.md and
docs/DIAGRAM_LOGICAL.md.
"""

import struct
import zlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.sections.base import BaseSection
from app.sections.mfdh import MFDH
from app.sections.mith import MITH
from app.sections.msdh import MSDH
from app import (
    HEADER_SIZE,
    MAX_CRYPT_LEN,
    UNKNOWN_STATIC_4_0C,
    UNKNOWN_STATIC_4_3C,
    UNKNOWN_STATIC_4_40,
    UNKNOWN_STATIC_4_50,
    UNKNOWN_STATIC_4_6C,
)
from app.settings import DEBUG


class ITLHeader(BaseSection):
    """The 144-byte big-endian envelope header.

    Known fields are parsed into attributes and written back by
    to_bytes; every other byte is preserved verbatim in raw.
    """

    MAGIC = b"hdfm"
    # The envelope header is always HEADER_SIZE bytes; the length field at
    # 0x04 is checked against the actual slice by __init__.
    MIN_LEN = HEADER_SIZE

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_LIB_LEN = 0x08
    OFF_LIB_VERSION = 0x0C
    OFF_ITUNES_VERSION_LEN = 0x10
    OFF_ITUNES_VERSION = 0x11
    OFF_VERSION_END = 0x30
    OFF_MSDH_COUNT = 0x30
    OFF_LIBRARY_PID = 0x34
    OFF_TRACK_COUNT = 0x44
    OFF_PLAYLIST_COUNT = 0x48
    OFF_ALBUM_COUNT = 0x4C
    OFF_ARTIST_COUNT = 0x54
    OFF_CRYPT_LEN = 0x5C
    OFF_TIMEZONE = 0x64
    OFF_LIB_UPDATE_TIMESTAMP = 0x70

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < self.MIN_LEN:
            raise ValueError(f"header too short: {len(raw_data)} bytes")
        self.raw = bytes(raw_data)

        if self.raw[self.OFF_MAGIC:self.OFF_MAGIC + 4] != self.MAGIC:
            raise ValueError(f"not an iTunes library: {self.raw[:4]!r}")

        self.header_len = struct.unpack_from(">I", self.raw, self.OFF_HEADER_LEN)[0]
        if self.header_len != len(self.raw):
            raise ValueError(
                f"header length field {self.header_len} != actual {len(self.raw)}"
            )

        self.lib_len = struct.unpack_from(">I", self.raw, self.OFF_LIB_LEN)[0]
        self.lib_version = struct.unpack_from(">I", self.raw, self.OFF_LIB_VERSION)[0]

        self.itunes_version_len = self.raw[self.OFF_ITUNES_VERSION_LEN]
        version_end = self.OFF_ITUNES_VERSION + self.itunes_version_len
        self.itunes_version = (
            self.raw[self.OFF_ITUNES_VERSION:version_end]
            .decode("ascii", "replace")
            .rstrip("\x00")
        )

        self.msdh_count = struct.unpack_from(">I", self.raw, self.OFF_MSDH_COUNT)[0]
        self.library_pid = struct.unpack_from(">Q", self.raw, self.OFF_LIBRARY_PID)[0]
        self.track_count = struct.unpack_from(">I", self.raw, self.OFF_TRACK_COUNT)[0]
        self.playlist_count = struct.unpack_from(">I", self.raw, self.OFF_PLAYLIST_COUNT)[0]
        self.album_count = struct.unpack_from(">I", self.raw, self.OFF_ALBUM_COUNT)[0]
        self.artist_count = struct.unpack_from(">I", self.raw, self.OFF_ARTIST_COUNT)[0]
        self.crypt_len = struct.unpack_from(">I", self.raw, self.OFF_CRYPT_LEN)[0]
        # Signed: offsets west of UTC are negative (e.g. -18000 for US Eastern).
        self.timezone_offset_sec = struct.unpack_from(">i", self.raw, self.OFF_TIMEZONE)[0]
        self.lib_update_timestamp = struct.unpack_from(
            ">I", self.raw, self.OFF_LIB_UPDATE_TIMESTAMP
        )[0]
        # 0x3C, 0x40, 0x50, 0x58, 0x6C are still unknown (see the
        # UNKNOWN_STATIC_* constants above); they stay in self.raw and are
        # preserved by to_bytes().

    def verify(self) -> None:
        """Check the envelope's verified invariants.

        The header must be exactly HEADER_SIZE bytes and the stored raw
        header must match header_len, the lib_version
        field and the unknown-static bytes at 0x3C/0x40/0x50/0x6C must
        match the constants verified against the live library and 29
        snapshots (app/__init__.py), the 0x68..0x6B gap must be zero, and
        the iTunes version must fit its field and be re-encodable as
        ASCII. Content-dependent fields (counts, timestamps, 0x58) are
        not checked. Raises ValueError on the first mismatch.
        """
        if self.header_len != HEADER_SIZE:
            raise ValueError(
                f"envelope header length {self.header_len} != {HEADER_SIZE}"
            )
        if len(self.raw) != self.header_len:
            raise ValueError(
                f"envelope raw header {len(self.raw)} bytes != "
                f"header_len {self.header_len}"
            )
        if self.lib_version != UNKNOWN_STATIC_4_0C:
            raise ValueError(
                f"envelope lib_version 0x{self.lib_version:08X} != "
                f"0x{UNKNOWN_STATIC_4_0C:08X}"
            )
        if self.itunes_version_len > self.OFF_VERSION_END - self.OFF_ITUNES_VERSION:
            raise ValueError(
                f"envelope iTunes version length {self.itunes_version_len} "
                f"overruns the version field"
            )
        try:
            self.itunes_version.encode("ascii")
        except UnicodeEncodeError:
            raise ValueError(
                f"envelope iTunes version {self.itunes_version!r} is not ASCII"
            )
        for offset, label, expected in (
            (0x3C, "unknown_3C", UNKNOWN_STATIC_4_3C),
            (0x40, "unknown_40", UNKNOWN_STATIC_4_40),
            (0x50, "unknown_50", UNKNOWN_STATIC_4_50),
        ):
            value = struct.unpack_from(">I", self.raw, offset)[0]
            if value != expected:
                raise ValueError(
                    f"envelope {label} 0x{value:08X} != 0x{expected:08X}"
                )
        if self.raw[0x68:0x6C] != b"\x00" * 4:
            raise ValueError(
                f"envelope 0x68..0x6B gap is {self.raw[0x68:0x6C]!r}, "
                f"expected four zero bytes"
            )
        value = struct.unpack_from(">I", self.raw, 0x6C)[0]
        if value != UNKNOWN_STATIC_4_6C:
            raise ValueError(
                f"envelope unknown_6C 0x{value:08X} != 0x{UNKNOWN_STATIC_4_6C:08X}"
            )

    def __repr__(self):
        return (
            "ITLHeader("
            f"itunes_version={self.itunes_version!r}, "
            f"lib_version=0x{self.lib_version:08X}, "
            f"library_pid=0x{self.library_pid:016X}, "
            f"file_len={self.lib_len}, "
            f"crypt_len={self.crypt_len}, "
            f"sections={self.msdh_count}, "
            f"tracks={self.track_count}, "
            f"playlists={self.playlist_count}, "
            f"albums={self.album_count}, "
            f"artists={self.artist_count}, "
            f"tz_offset={self.timezone_offset_sec:+d}s, "
            f"updated={self.lib_update_timestamp}"
            ")"
        )

    def to_bytes(self, body_len: int | None = None, crypt_len: int | None = None) -> bytes:
        """Serialize the header, patching known fields.

        body_len is the compressed body length; when supplied, the total
        file length at 0x08 is recomputed. crypt_len updates the encrypted
        prefix length at 0x5C. Unknown fields are copied from self.raw.
        """
        out = bytearray(self.raw)

        if body_len is not None:
            self.lib_len = len(out) + body_len
        if crypt_len is not None:
            self.crypt_len = crypt_len

        struct.pack_into(">I", out, self.OFF_LIB_LEN, self.lib_len)
        struct.pack_into(">I", out, self.OFF_LIB_VERSION, self.lib_version)

        version = self.itunes_version.encode("ascii")
        self.itunes_version_len = len(version)
        out[self.OFF_ITUNES_VERSION_LEN] = self.itunes_version_len
        out[self.OFF_ITUNES_VERSION:self.OFF_VERSION_END] = b"\x00" * (
            self.OFF_VERSION_END - self.OFF_ITUNES_VERSION
        )
        out[self.OFF_ITUNES_VERSION:self.OFF_ITUNES_VERSION + len(version)] = version

        struct.pack_into(">I", out, self.OFF_MSDH_COUNT, self.msdh_count)
        struct.pack_into(">Q", out, self.OFF_LIBRARY_PID, self.library_pid)
        struct.pack_into(">I", out, self.OFF_TRACK_COUNT, self.track_count)
        struct.pack_into(">I", out, self.OFF_PLAYLIST_COUNT, self.playlist_count)
        struct.pack_into(">I", out, self.OFF_ALBUM_COUNT, self.album_count)
        struct.pack_into(">I", out, self.OFF_ARTIST_COUNT, self.artist_count)
        struct.pack_into(">I", out, self.OFF_CRYPT_LEN, self.crypt_len)
        struct.pack_into(">i", out, self.OFF_TIMEZONE, self.timezone_offset_sec)
        struct.pack_into(
            ">I", out, self.OFF_LIB_UPDATE_TIMESTAMP, self.lib_update_timestamp
        )
        return bytes(out)


class ITL:
    """Minimal reader/writer for the iTunes Library.itl envelope.

    The body is a zlib stream whose first crypt_len bytes are
    AES-128-ECB encrypted. Re-compressing the decrypted body does not
    reproduce the original compressed bytes: zlib output depends on the
    compressor version and parameters. The invariant that matters is that
    ITL(ITL(data).to_bytes()).body == ITL(data).body.
    """

    body_key = b"BHUILuilfghuila3"
    header_tag = b"hdfm"
    body_top_level_tag = b"msdh"

    def __init__(self, data: bytes):
        assert data[:4] == self.header_tag, "not an iTunes library"
        self.header_len = struct.unpack_from(">I", data, ITLHeader.OFF_HEADER_LEN)[0]
        assert 8 <= self.header_len <= len(data), self.header_len

        # Keep the entire envelope header verbatim. The old code used
        # data[8:4 + header_len], which accidentally swallowed the first
        # four bytes of the body and shifted the AES stream on write.
        self.raw_header = data[: self.header_len]
        self.header = ITLHeader(self.raw_header)
        self.compressed_body = data[self.header_len:]

        assert len(data) == self.header.lib_len, (
            f"file length {len(data)} != header field at 0x08 {self.header.lib_len}"
        )

        self.body = self.decrypt_body(self.compressed_body)
        self.inner_sections = self.parse_msdh_sections(self.body)
        self.verify()

    @property
    def lib_len(self) -> int:
        return self.header.lib_len

    # todo: crypt_len is the only field with a fan-out setter so far. The
    #   other fields duplicated between the envelope header and mfdh
    #   (itunes_version, msdh_count, library_pid, track_count,
    #   playlist_count, album_count, artist_count, timezone_offset_sec,
    #   lib_update_timestamp, unknown_58) still need one: setting them on a
    #   single header desyncs the pair. Counts/timestamps stay verbatim
    #   (iTunes recomputes its own), so any such setter must fan out without
    #   bumping them.
    @property
    def crypt_len(self) -> int:
        return self.header.crypt_len

    @crypt_len.setter
    def crypt_len(self, value: int):
        # setting envelope value
        self.header.crypt_len = value
        # setting encapsulated headers values - now only in MFDH
        for section in self.inner_sections:
            if section.inner_sections and isinstance(section.inner_sections[0], MFDH):
                section.inner_sections[0].crypt_len = value

    def decrypt_body(self, body_data: bytes) -> bytes:
        """Decrypt the prefix, then decompress the whole zlib stream."""
        assert self.header.crypt_len <= len(body_data), self.header.crypt_len
        n = min(self.header.crypt_len, len(body_data)) & ~0xF

        dec = Cipher(algorithms.AES(self.body_key), modes.ECB()).decryptor()
        prefix = dec.update(body_data[:n]) + dec.finalize()
        plain = zlib.decompress(prefix + body_data[n:])

        if DEBUG:
            with open('/tmp/parsed_body', 'wb') as f:
                f.write(plain)

        assert plain[:4] == self.body_top_level_tag, plain[:4]
        return plain

    def parse_msdh_sections(self, msdh_data: bytes) -> list[MSDH]:
        """
        This all section is little endian.
        All 14 msdh headers are exactly 96 bytes, and bytes 16..96 are all zeros in every single one.
        So the msdh header carries only four real fields: magic, header length (96), total length,
        and a subtype (16=mfdh, 12=mhgh, 9=mlah, 11=mlih, 1 and 13=the two mlth, 20=mlqh, 23=stsh,
        2 and 14=the two mlph, 21=mlsh, 19=xml blob, 4=file blob, 15=mlrh).
        Each msdh partition holds one of lower-level tags: mfdh, mhgh, mlah etc. Two last partitions contain raw blobs (described below)
        Second one is for purchased tracks.
        Independent of what section type is inner - MSDH is always the same structure.
        """
        #   - mfdh header (240 bytes fixed?)  It carries the global library state and embedded plists. mfdh also contains embedded plists with per-track play-state keys (bktm, hbpl, plct, tstm, version). We read around them, but whether a writer must keep them in sync is still open.
        #   - mhgh library info
        #   - mlah - album wrapper for miah (albums)
        #   - mlih - artist wrapper for miih (artists)
        #   - two (why?) mlth track lists: the mlth header field at +8 is an item count. The mith track header is 756 bytes, followed by mhoh string elements.
        #   - mlph wrapper for miph (playlists)
        #   - some unknown sections at the end: mlqh, stsh, mlsh, mlrh
        #   - raw blobs? xml, file
        sections = []
        offset = 0
        while offset < len(self.body):
            total_len = struct.unpack_from("<I", self.body, offset + 8)[0]
            sec = MSDH(self.body[offset:offset + total_len], offset)
            sections.append(sec)
            offset = sec.end

        # last offset at the end of the body
        assert offset == len(self.body)
        assert len(sections) == self.header.msdh_count
        return sections

    def tracks(self) -> list[MITH]:
        """All mith records across the mlth sections (main + purchased)."""
        out: list[MITH] = []
        for sec in self.inner_sections:
            if sec.kind == "mlth":
                out.extend(sec.inner_sections[0].items)
        return out

    def _verify_sections(self, body_len: int) -> None:
        """Cascade the integrity checks into every section.

        body_len is the uncompressed body length the mfdh block must
        account for. Raises ValueError on the first mismatch.
        """
        for sec in self.inner_sections:
            sec.verify(self.header, body_len)

    def _inmemory_dump(self):
        """Serialize the sections into the plaintext body.

        Patches the derived mfdh fields into the output first — the
        uncompressed length is recomputed from the section totals — so
        the dump is always self-consistent regardless of the edits that
        happened before it. This is the body that verify checks and
        compress_body writes; as a side effect it refreshes
        MFDH.uncompressed_len on the parsed block.
        """
        body_len = sum(sec.total_len for sec in self.inner_sections)
        for sec in self.inner_sections:
            if sec.inner_sections and isinstance(sec.inner_sections[0], MFDH):
                sec.inner_sections[0].uncompressed_len = body_len + HEADER_SIZE
        body = b"".join(sec.dump for sec in self.inner_sections)
        if len(body) != body_len:
            raise ValueError(
                f"serialized size {len(body)} != sum of section total_len "
                f"{body_len}: a section frame is desynced from its payload"
            )
        self.body = body

    def _verify_dump(self) -> None:
        """Verify the dumped body: msdh frame walk plus the section cascade.

        Walks the actual bytes that would be written: every section must
        be a well-formed msdh frame, the frames must be contiguous and
        cover the body exactly. Then the semantic cascade runs against
        the dumped length, so the mfdh uncompressed length is compared
        with the size that will actually be written. Raises ValueError
        on the first mismatch.
        """
        offset = 0
        while offset < len(self.body):
            if str(self.body[offset:offset + 4]) != str(MSDH.MAGIC):
                raise ValueError(f"dump at 0x{offset:X}: not an msdh section")
            header_len = struct.unpack_from("<I", self.body, offset + 4)[0]
            total_len = struct.unpack_from("<I", self.body, offset + 8)[0]
            if not 16 <= header_len <= total_len:
                raise ValueError(
                    f"dump at 0x{offset:X}: header_len {header_len} out of "
                    f"bounds for total_len {total_len}"
                )
            if offset + total_len > len(self.body):
                raise ValueError(
                    f"dump at 0x{offset:X}: total_len {total_len} runs past "
                    f"the self.body end 0x{len(self.body):X}"
                )
            offset += total_len
        if offset != len(self.body):
            raise ValueError(
                f"dump sections cover 0x{offset:X} != self.body length 0x{len(self.body):X}"
            )
        self._verify_sections(len(self.body))

    def verify(self) -> None:
        """Check the whole library on its dumped representation.

        Dumps the sections first (refreshing the derived mfdh fields), so
        the size comparisons run against the bytes that would actually be
        written, not against stale attribute values — safe any time after
        construction, edits included. After a parse, __init__
        additionally requires the dump to equal the decrypted body.
        Raises ValueError on the first mismatch.
        """
        self._inmemory_dump()
        self.header.verify()
        if len(self.inner_sections) != self.header.msdh_count:
            raise ValueError(
                f"parsed {len(self.inner_sections)} msdh sections != "
                f"header msdh_count {self.header.msdh_count}"
            )
        self._verify_dump()

    def compress_body(self) -> bytes:
        """Recompress and encrypt the current body.

        The body comes from dump — the sections serialized with the
        derived mfdh fields patched in — and is fully verified before
        writing, so an inconsistent edit can never reach the file.
        The encrypted prefix length n is derived from the compressed
        size (capped at MAX_CRYPT_LEN, block-aligned); when it differs
        from the stored value, the block is re-dumped with the new value
        and recompressed, so the envelope and mfdh always carry the same
        value that is finally written.
        """
        self._inmemory_dump()
        self._verify_dump()
        compressed = zlib.compress(self.body)
        n = min(MAX_CRYPT_LEN, len(compressed)) & ~0xF
        if n != self.crypt_len:
            self.crypt_len = n
            self._inmemory_dump()
            self._verify_dump()
            compressed = zlib.compress(self.body)
            assert min(MAX_CRYPT_LEN, len(compressed)) & ~0xF == n, (
                "crypt_len fixpoint did not settle"
            )

        enc = Cipher(algorithms.AES(self.body_key), modes.ECB()).encryptor()
        prefix = enc.update(compressed[:n]) + enc.finalize()
        return prefix + compressed[n:]

    def to_bytes(self) -> bytes:
        body = self.compress_body()
        header = self.header.to_bytes(body_len=len(body))
        return header + body

    def __repr__(self):
        return f"header size: {len(self.raw_header)}, uncompressed body: {len(self.body)}"
