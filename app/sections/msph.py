"""Запись msph и её дочерние элементы."""
import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH

class MSPH(BaseSection):
    MAGIC: bytes = b'msph'

    def __init__(self, data: bytes, offset: int = 0):
        super().__init__()
        if len(data) < 12 or data[:4] != self.MAGIC:
            raise ValueError('invalid msph record')
        self.offset = offset
        self.magic = self.MAGIC
        self.raw = bytes(data)
        self.header_len, self.total_len = struct.unpack_from('<II', data, 4)
        if not 12 <= self.header_len <= self.total_len == len(data):
            raise ValueError('msph: invalid record lengths')
        self.child_count = struct.unpack_from('<I', data, 12)[0] if self.header_len >= 16 else None
        self.inner_sections = []
        pos = self.header_len
        while pos + 8 <= len(data):
            tag = data[pos:pos + 4]
            if tag not in (MHOH.MAGIC,):
                break
            if pos + 12 > len(data):
                raise ValueError('msph: truncated child')
            size = struct.unpack_from('<I', data, pos + 8)[0]
            if size < 12 or pos + size > len(data):
                raise ValueError('msph: invalid child length')
            chunk = data[pos:pos + size]
            self.inner_sections.append(MHOH(chunk, offset + pos))
            pos += size
        self.section_end = pos

    def verify(self):
        if self.child_count is not None and self.child_count != len(self.inner_sections):
            raise ValueError('msph: child count mismatch')
        if self.section_end != len(self.raw):
            raise ValueError('msph: unparsed record payload')
        self.verify_inner()

    @property
    def dump(self):
        return self.raw[:self.header_len] + b''.join(x.dump for x in self.inner_sections)
