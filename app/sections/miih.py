import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class MIIH(BaseSection):
    """Запись артиста; смещения относятся к payload родительского mlih."""

    MAGIC = b"miih"

    def __init__(self, raw_data: bytes, offset: int = 0):
        super().__init__()
        if len(raw_data) < 16 or raw_data[:4] != self.MAGIC:
            raise ValueError(f"invalid miih record at 0x{offset:X}")
        self.offset = offset
        self.header_len, self.total_len, self.child_count = struct.unpack_from(
            "<III", raw_data, 4
        )
        if not 16 <= self.header_len <= self.total_len <= len(raw_data):
            raise ValueError(f"miih at 0x{offset:X}: invalid record lengths")
        self.end = offset + self.total_len
        self.raw = bytes(raw_data[:self.total_len])
        self.raw_header = self.raw[:self.header_len]
        self.inner_sections: list[MHOH] = []
        off = self.header_len
        while off + 16 <= self.total_len and self.raw.startswith(MHOH.MAGIC, off):
            total = struct.unpack_from("<I", self.raw, off + 8)[0]
            if total < 16 or off + total > self.total_len:
                raise ValueError(f"miih at 0x{offset:X}: invalid mhoh length {total}")
            self.inner_sections.append(MHOH(self.raw[off:off + total], offset + off))
            off += total
        self.section_end = offset + off

    @property
    def strings(self) -> dict[str, str]:
        return {el.name: el.value for el in self.inner_sections
                if el.name is not None and el.value is not None}

    @property
    def unknown(self) -> list[tuple[int, int, int]]:
        return [(el.type, el.payload_offset, el.payload_len)
                for el in self.inner_sections
                if el.payload_len > 0 and (el.value is None or el.name is None)]

    def verify(self) -> None:
        if not 16 <= self.header_len <= self.total_len or len(self.raw) != self.total_len:
            raise ValueError(f"miih at 0x{self.offset:X}: invalid record lengths")
        if self.end != self.offset + self.total_len:
            raise ValueError(f"miih at 0x{self.offset:X}: invalid end")
        if self.child_count != len(self.inner_sections):
            raise ValueError(f"miih at 0x{self.offset:X}: child count mismatch")
        if self.section_end != self.end:
            raise ValueError(f"miih at 0x{self.offset:X}: incomplete mhoh chain")
        self.verify_inner()

    @property
    def dump(self) -> bytes:
        out = bytearray(self.raw)
        out[:4] = self.MAGIC
        struct.pack_into("<III", out, 4, self.header_len, self.total_len, self.child_count)
        return bytes(out)

    def __repr__(self):
        return (f"MIIH(offset=0x{self.offset:X}, total_len=0x{self.total_len:X}, "
                f"mhohs={len(self.inner_sections)})")
