"""Запись miph и её дочерние элементы."""
import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH
from app.sections.mtph import MTPH

class MIPH(BaseSection):
    MAGIC: bytes = b'miph'

    def __init__(self, data: bytes, offset: int = 0):
        super().__init__()
        if len(data) < 12 or data[:4] != self.MAGIC:
            raise ValueError('invalid miph record')
        self.offset = offset
        self.magic = self.MAGIC
        self.raw = bytes(data)
        self.header_len, self.total_len = struct.unpack_from('<II', data, 4)
        if not 12 <= self.header_len <= self.total_len == len(data):
            raise ValueError('miph: invalid record lengths')
        self.inner_sections = []
        pos = self.header_len
        while pos + 8 <= len(data):
            tag = data[pos:pos + 4]
            if tag not in (MHOH.MAGIC, MTPH.MAGIC):
                break
            if pos + 12 > len(data):
                raise ValueError('miph: truncated child')
            size = struct.unpack_from('<I', data, pos + 8)[0]
            if size < 12 or pos + size > len(data):
                raise ValueError('miph: invalid child length')
            chunk = data[pos:pos + size]
            self.inner_sections.append(MHOH(chunk, offset + pos) if tag == MHOH.MAGIC else MTPH(chunk, offset + pos))
            pos += size
        self.section_end = pos
        # Тип записи: 4 — корень, 5 — папка; различие 6/7 не установлено.
        self.kind = struct.unpack_from('<I', data, 12)[0] if self.header_len >= 16 else None
        self.pid = struct.unpack_from('<Q', data, 432)[0] if self.header_len >= 440 else None
        self.parent_pid = struct.unpack_from('<Q', data, 520)[0] if self.header_len >= 528 else None
        self.distinguished_kind = struct.unpack_from('<I', data, 0x239)[0] if self.header_len >= 0x23d else None

    def verify(self):
        if self.section_end != len(self.raw):
            raise ValueError('miph: unparsed record payload')
        self.verify_inner()

    @property
    def dump(self):
        return self.raw[:self.header_len] + b''.join(x.dump for x in self.inner_sections)
