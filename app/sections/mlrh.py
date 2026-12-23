"""Секция mlrh и её записи mprh."""
import struct

from app.sections.base import BaseSection
from app.sections.mprh import MPRH


class MLRH(BaseSection):
    MAGIC = b'mlrh'

    def __init__(self, data: bytes):
        super().__init__()
        if len(data) < 12 or data[:4] != self.MAGIC:
            raise ValueError('invalid mlrh block')
        self.raw = bytes(data)
        self.header_len, self.item_count = struct.unpack_from('<II', data, 4)
        if not 12 <= self.header_len <= len(data):
            raise ValueError('invalid mlrh header length')
        self.unknown_header = data[12:self.header_len]
        self.inner_sections: list[MPRH] = []
        pos = self.header_len
        for _ in range(self.item_count):
            if pos + 8 > len(data) or data[pos:pos + 4] != MPRH.MAGIC:
                raise ValueError(f'mlrh: missing or truncated mprh at {pos}')
            size = struct.unpack_from('<I', data, pos + 4)[0]
            if size < 8 or pos + size > len(data):
                raise ValueError(f'mlrh: invalid mprh length {size} at {pos}')
            self.inner_sections.append(MPRH(data[pos:pos + size], pos))
            pos += size
        self.section_end = pos

    def verify(self):
        if self.item_count != len(self.inner_sections) or self.section_end != len(self.raw):
            raise ValueError('mlrh: record count or payload mismatch')
        self.verify_inner()

    @property
    def dump(self):
        return self.raw[:self.header_len] + b''.join(x.dump for x in self.inner_sections)
