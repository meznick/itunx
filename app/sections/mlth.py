import struct

from app.sections.base import BaseSection
from app.sections.mith import MITH


class MLTH(BaseSection):
    """Список записей mith; смещения записей абсолютны в теле библиотеки."""

    MAGIC = b"mlth"

    def __init__(self, raw_data: bytes, offset: int = 0):
        super().__init__()
        if len(raw_data) < 12 or raw_data[:4] != self.MAGIC:
            raise ValueError("invalid mlth block")
        self.raw = bytes(raw_data)
        self.offset = offset
        self.header_len, self.item_count = struct.unpack_from("<II", self.raw, 4)
        if not 12 <= self.header_len <= len(self.raw):
            raise ValueError("mlth header length out of bounds")
        self._offsets = None
        self._items = None
        self._first_item = None

    def record_offsets(self) -> list[int]:
        if self._offsets is None:
            offsets = []
            off = self.header_len
            for _ in range(self.item_count):
                if off + 12 > len(self.raw) or self.raw[off:off + 4] != MITH.MAGIC:
                    break
                total = struct.unpack_from("<I", self.raw, off + 8)[0]
                if total < 12 or off + total > len(self.raw):
                    raise ValueError(f"mlth: invalid mith length {total} at +0x{off:X}")
                offsets.append(off)
                off += total
            self._offsets = offsets
        return self._offsets

    def _parse_record(self, rel: int) -> MITH:
        total = struct.unpack_from("<I", self.raw, rel + 8)[0]
        item = MITH(self.raw[rel:rel + total], self.offset + rel)
        item.verify()
        return item

    @property
    def items(self) -> list[MITH]:
        if self._items is None:
            self._items = [self._parse_record(rel) for rel in self.record_offsets()]
        return self._items

    @property
    def first_item(self) -> MITH | None:
        if self._first_item is None:
            offsets = self.record_offsets()
            if offsets:
                self._first_item = self._parse_record(offsets[0])
        return self._first_item

    def verify(self) -> None:
        offsets = self.record_offsets()
        if len(offsets) != self.item_count:
            raise ValueError("mlth item count mismatch")
        end = self.header_len
        if offsets:
            end = offsets[-1] + struct.unpack_from("<I", self.raw, offsets[-1] + 8)[0]
        if end != len(self.raw):
            raise ValueError("mlth records do not cover payload")
        for item in self.items:
            item.verify()

    @property
    def dump(self) -> bytes:
        return self.raw

    def __repr__(self):
        return f"MLTH(header_len=0x{self.header_len:X}, items={self.item_count})"
