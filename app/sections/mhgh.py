import struct

from app import TEXT_ENCODINGS
from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class MHGH(BaseSection):
    """
    The mhgh block: library-level info and the media-folder path.

    The block opens with a variable-length little-endian header (magic,
    header length, child count, one unknown u32, then reserved bytes up to
    the header length) followed by ``mhoh`` entries with **24-byte** headers
    (the standard mhoh header is 16). The entries are of types 503, 508,
    511, 514 and 517; only 508 carries the usual enc/slen/8-zero string
    layout, type 511 (the media-folder path) is a bare UTF-16LE string, and
    503/514/517 have opaque binary payloads.
    """

    MAGIC = b"mhgh"

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_CHILD_COUNT = 0x08
    OFF_UNKNOWN_0C = 0x0C
    # The reserved header region between 0x10 and ``header_len`` is
    # preserved verbatim; its semantics are still unknown.

    # Entry types seen in the mhgh block (NOTES.md §3.6.1). 511 is the
    # verified media-folder path; 514 starts with an ``<?xml`` plist;
    # 517 is described as a nested msdh in NOTES, but in the live library
    # its payload is a 16-byte blob, not an msdh magic. 508 decodes to the
    # library display name ("user — медиатека") — plausible, unverified.
    ENTRY_NAMES = {
        503: "binary_503",
        508: "library_name",
        511: "media_folder",
        514: "xml_plist",
        517: "binary_517",
    }

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < 16:
            raise ValueError(f"mhgh block too short: {len(raw_data)} bytes")
        self.raw = bytes(raw_data)

        if self.raw[self.OFF_MAGIC:self.OFF_MAGIC + 4] != self.MAGIC:
            raise ValueError(f"not an mhgh block: {self.raw[:4]!r}")

        self.header_len = struct.unpack_from("<I", self.raw, self.OFF_HEADER_LEN)[0]
        if not 16 <= self.header_len <= len(self.raw):
            raise ValueError(
                f"mhgh header length {self.header_len} out of bounds "
                f"(block is {len(self.raw)} bytes)"
            )

        self.child_count = struct.unpack_from(
            "<I", self.raw, self.OFF_CHILD_COUNT
        )[0]
        self.unknown_0C = struct.unpack_from("<I", self.raw, self.OFF_UNKNOWN_0C)[0]

        # Walk the mhoh entries. MHOH parses the structure; the strings are
        # decoded here because the mhgh variants do not follow the standard
        # TEXT_MHOH_TYPES layout (and 508 is not in that set anyway).
        self.entries: list[MHOH] = []
        self.entry_values: dict[str, str] = {}
        off = self.header_len
        while off + 16 <= len(self.raw) and self.raw.startswith(MHOH.MAGIC, off):
            el = MHOH(self.raw, off)
            name = self.ENTRY_NAMES.get(el.type, f"type_{el.type}")
            if el.type == 511:
                # Bare UTF-16LE string, no enc/slen (VERIFIED: the UNC
                # media-folder path, cross-checked with XML "Music Folder").
                stop = min(el.end, len(self.raw))
                self.entry_values[name] = self.raw[el.payload_offset:stop].decode(
                    "utf-16-le", "replace"
                ).rstrip("\x00")
            elif el.type == 508:
                # Standard string layout: enc, byte length, 8 zeros, data.
                enc = struct.unpack_from("<I", self.raw, el.payload_offset)[0]
                data_len = struct.unpack_from(
                    "<I", self.raw, el.payload_offset + 4
                )[0]
                data_offset = el.payload_offset + 16
                stop = min(data_offset + data_len, el.end)
                self.entry_values[name] = self.raw[data_offset:stop].decode(
                    TEXT_ENCODINGS.get(enc, "utf-8"), "replace"
                )
            else:
                # do not parse containers that are useless (xml, unknowns)
                pass
            self.entries.append(el)
            if el.total_len <= 0:
                break
            off += el.total_len
        # Offset where the walk stopped; verify() checks it covers the
        # payload exactly (no trailing garbage, no early stop).
        self.entries_end = off

    def verify(self) -> None:
        """
        Check the block's internal invariants.

        The child count at +8 must equal the number of walked entries (in
        our iTunes version it is a count, not a length — NOTES §3.6.1),
        the entries must cover the payload exactly, and the serialized
        payload must not change size. Raises ``ValueError`` on the first
        mismatch.
        """
        if len(self.dump) != len(self.raw):
            raise ValueError(
                f"mhgh payload serialized to {len(self.dump)} != "
                f"{len(self.raw)}"
            )

        if self.child_count != len(self.entries):
            raise ValueError(
                f"mhgh child count {self.child_count} != "
                f"{len(self.entries)} walked entries"
            )

        if self.entries_end != len(self.raw):
            raise ValueError(
                f"mhgh entries end at 0x{self.entries_end:X}, "
                f"payload ends at 0x{len(self.raw):X}"
            )

        # Cascade down: each entry re-checks its own frame layout. For the
        # standard text types (in mith records) MHOH.verify also flags a
        # declared text length that bleeds past the element; 508 is not in
        # TEXT_MHOH_TYPES, so mhgh re-checks that layout itself below.
        for el in self.entries:
            el.verify()
            if el.type == 508:
                data_len = struct.unpack_from(
                    "<I", self.raw, el.payload_offset + 4
                )[0]
                if el.payload_offset + 16 + data_len > el.end:
                    raise ValueError(
                        f"mhgh 508 entry at 0x{el.offset:X}: text length "
                        f"{data_len} runs past the element end 0x{el.end:X}"
                    )

    @property
    def media_folder(self) -> str | None:
        """The type-511 media-folder path (UNC), or None for libraries
        without the field (the old DEV corpus had none — NOTES §3.6.1)."""
        return self.entry_values.get("media_folder")

    @property
    def library_name(self) -> str | None:
        """The type-508 string; reads like the library display name, but
        the semantics are not verified yet."""
        return self.entry_values.get("library_name")

    @property
    def dump(self) -> bytes:
        """Serialize the block, patching known header fields.

        Unknown bytes, the reserved header region and the entry bytes are
        copied from ``self.raw``; every field parsed in ``__init__`` is
        re-packed little-endian from its current attribute value, so header
        edits are reflected on write. Entries are never rebuilt — editing
        them would change the section size and the msdh total_len.
        """
        out = bytearray(self.raw)
        out[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC
        struct.pack_into("<I", out, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into("<I", out, self.OFF_CHILD_COUNT, self.child_count)
        struct.pack_into("<I", out, self.OFF_UNKNOWN_0C, self.unknown_0C)
        return bytes(out)

    def __repr__(self):
        return (
            "MHGH("
            f"header_len=0x{self.header_len:X}, "
            f"children={self.child_count}, "
            f"entries={len(self.entries)}, "
            f"media_folder={self.media_folder!r}"
            ")"
        )
