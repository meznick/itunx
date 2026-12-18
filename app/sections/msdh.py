import struct

from typing import TYPE_CHECKING

from app.sections.base import BaseSection
from app.sections.mhgh import MHGH
from app.sections.mith import MITH
from app.sections.mfdh import MFDH
from app.sections.mlah import MLAH
from app.sections.raw import Raw

if TYPE_CHECKING:
    # Annotations only; a runtime import would cycle (parser imports msdh).
    from app.parser import ITLHeader


class MSDH(BaseSection):
    MAGIC = b"msdh"

    # Section subtype -> child magic. Subtypes 1 and 13 are both mlth
    # (the main and the purchased track lists), 2 and 14 both mlph.
    SUBTYPES = {
        16: "mfdh", 12: "mhgh", 9: "mlah", 11: "mlih",
        1: "mlth", 13: "mlth", 20: "mlqh", 23: "stsh",
        2: "mlph", 14: "mlph", 21: "mlsh",
        19: "raw_xml", 4: "raw_file", 15: "mlrh",
    }
    # Raw subtypes hold payload bytes instead of a child section magic.
    RAW_SUBTYPES = {4, 19}

    def __init__(self, raw_data: bytes, offset: int):
        super().__init__()
        assert raw_data[offset:offset + 4] == self.MAGIC
        self.offset = offset
        self.header_len = struct.unpack_from("<I", raw_data, offset + 4)[0]
        self.total_len = struct.unpack_from("<I", raw_data, offset + 8)[0]
        self.subtype = struct.unpack_from("<I", raw_data, offset + 12)[0]

        assert 16 <= self.header_len <= self.total_len
        self.end = offset + self.total_len
        assert self.end <= len(raw_data)

        self._raw = raw_data[offset:offset + self.header_len]
        self.kind = self.SUBTYPES.get(self.subtype, f"unknown_{self.subtype}")
        self.child = None if self.subtype in self.RAW_SUBTYPES \
            else raw_data[offset + self.header_len: offset + self.header_len + 4]

        # todo: remove:
        #   self.payload + self.replace_payload
        #   instead of payload use "raw data class" with bytes in "raw" property
        self.payload = raw_data[offset + self.header_len:self.end]
        # Kept for the lazy item walkers below; bytes are immutable, so
        # this is a reference, not a copy.
        # todo: remove full raw itl from properties
        self._raw_data = raw_data
        self._item_offsets: list[int] | None = None
        self._items: "list[MITH] | None" = None
        self._first_item: "MITH | None" = None
        if self.subtype == 16:
            self._inner_sections.append(MFDH(self.payload))
        elif self.subtype == 12:
            self._inner_sections.append(MHGH(self.payload))
        elif self.subtype == 9:
            self._inner_sections.append(MLAH(self.payload))
        else:
            self._inner_sections.append(Raw(self.payload))

    @property
    def child_header_len(self) -> int | None:
        """
        Method for webapp (to refactor or remove later).
        Header length of the child block (mlth/mlph/...), None for raw.
        """
        if self.child is None:
            return None
        return struct.unpack_from("<I", self.payload, 4)[0]

    @property
    def item_count(self) -> int | None:
        """
        Method for webapp (to refactor or remove later).
        Item count from the child header (+8) for mlth/mlph sections.
        """
        if self.kind not in ("mlth", "mlph") or self.child is None:
            return None
        return struct.unpack_from("<I", self.payload, 8)[0]

    def item_offsets(self) -> list[int]:
        """
        Method for webapp (to refactor or remove later).
        Absolute offsets of the mith/miph records of a list section.
        """
        if self.kind not in ("mlth", "mlph") or self.child is None:
            return []
        if self._item_offsets is None:
            raw = self._raw_data
            child = self.offset + self.header_len
            off = child + struct.unpack_from("<I", raw, child + 4)[0]
            count = struct.unpack_from("<I", raw, child + 8)[0]
            offsets = []
            for _ in range(count):
                if raw[off:off + 4] not in (b"mith", b"miph"):
                    break
                offsets.append(off)
                off += struct.unpack_from("<I", raw, off + 8)[0]
            self._item_offsets = offsets
        return self._item_offsets or []

    @property
    def items(self) -> list["MITH"]:
        """
        Method for webapp (to refactor or remove later).
        Parsed mith records of an mlth section, in file order (cached).
        """
        if self.kind != "mlth":
            raise TypeError(f"section {self.kind!r} has no mith items")
        if self._items is None:
            self._items = [
                MITH(self._raw_data, off) for off in self.item_offsets()
            ]
        return self._items

    @property
    def first_item(self) -> "MITH | None":
        """
        Method for webapp (to refactor or remove later).
        First mith record of an mlth section, parsed once (cached).
        """
        if self.kind != "mlth":
            return None
        if self._first_item is None:
            offsets = self.item_offsets()
            if offsets:
                self._first_item = MITH(self._raw_data, offsets[0])
        return self._first_item

    def replace_payload(self, new_payload: bytes) -> None:
        """
        Замена непрозрачного payload'а списков/raw/
        unknown-секций с починкой `total_len` и child-magic. Для распарсенных
        секций (mfdh/mhgh/mlah) запрещена — их правят через атрибуты.
        """
        if self.inner_sections and not isinstance(self.inner_sections[0], Raw):
            raise ValueError(
                f"msdh {self.kind!r} at 0x{self.offset:X}: the payload is "
                f"parsed into an inner section; edit its fields instead"
            )
        self.payload = new_payload
        self.total_len = self.header_len + len(new_payload)
        self.end = self.offset + self.total_len
        header = bytearray(self.raw)
        struct.pack_into("<I", header, 8, self.total_len)
        self.raw = bytes(header)
        if self.subtype not in self.RAW_SUBTYPES:
            self.child = new_payload[:4]
        if self.inner_sections:
            self.inner_sections[0] = Raw(new_payload)

    def verify(self, envelope: "ITLHeader | None" = None,
               body_len: int | None = None) -> None:
        """Check the section frame and cascade into the parsed child.

        The serialized size (``raw_header`` plus the child's serialized
        payload, or the raw payload for unparsed subtypes) must equal
        ``total_len``. An mfdh child additionally requires the envelope
        and body length for its cross-checks; an mhgh or mlah child
        verifies without context. Raises ``ValueError`` on the first
        mismatch.
        """
        payload_len = (
            len(self.inner_sections[0].dump)
            if len(self.inner_sections) == 1
            else len(self.payload)
        )
        if len(self.raw) + payload_len != self.total_len:
            raise ValueError(
                f"msdh {self.kind!r} at 0x{self.offset:X}: serialized size "
                f"{len(self.raw)} + {payload_len} != "
                f"total_len {self.total_len}"
            )
        if len(self.inner_sections) == 1:
            if isinstance(self.inner_sections[0], MFDH):
                if envelope is None or body_len is None:
                    raise ValueError(
                        f"msdh mfdh at 0x{self.offset:X}: envelope and body "
                        f"length are required to verify the mfdh block"
                    )
                self.inner_sections[0].verify(envelope, body_len)
            else:
                self.inner_sections[0].verify()

    def __repr__(self):
        return (
            f"MSDH({self.kind!r}, subtype={self.subtype}, "
            f"offset=0x{self.offset:X}, header_len=0x{self.header_len:X}, "
            f"total_len=0x{self.total_len:X}, end=0x{self.end:X}, "
            f"payload_len=0x{len(self.payload):X})"
        )
