import struct

from app.sections.base import BaseSection
from app.sections.miih import MIIH


class MLIH(BaseSection):
    """Список записей артистов miih (msdh subtype 11)."""

    MAGIC = b"mlih"

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < 16 or raw_data[:4] != self.MAGIC:
            raise ValueError("invalid mlih block")
        self.raw = bytes(raw_data)
        self.header_len, self.item_count, self.unknown_0C = struct.unpack_from(
            "<III", self.raw, 4
        )
        if not 16 <= self.header_len <= len(self.raw):
            raise ValueError("mlih header length out of bounds")
        self.inner_sections: list[MIIH] = []
        off = self.header_len
        while off + 16 <= len(self.raw) and self.raw.startswith(MIIH.MAGIC, off):
            total = struct.unpack_from("<I", self.raw, off + 8)[0]
            if total < 16 or off + total > len(self.raw):
                raise ValueError(f"mlih: invalid miih length {total} at +0x{off:X}")
            self.inner_sections.append(MIIH(self.raw[off:off + total], off))
            off += total
        self.section_end = off

    def verify(self) -> None:
        if self.item_count != len(self.inner_sections):
            raise ValueError("mlih item count mismatch")
        if self.section_end != len(self.raw):
            raise ValueError("mlih records do not cover payload")
        self.verify_inner()

    @property
    def dump(self) -> bytes:
        head = bytearray(self.raw[:self.header_len])
        head[:4] = self.MAGIC
        struct.pack_into("<III", head, 4, self.header_len, self.item_count, self.unknown_0C)
        return bytes(head) + b"".join(rec.dump for rec in self.inner_sections)

    def __repr__(self):
        return (f"MLIH(header_len=0x{self.header_len:X}, items={self.item_count}, "
                f"records={len(self.inner_sections)})")
