"""Состояние cloud-обработчиков stsh и вложенные mhoh."""
import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class STSH(BaseSection):
    """
    STore Session Header.

    Класс содержит 2 plist: LoveCahce (пометка love возле трека/альбома),
    PlayActivityFeed.
    Оба xml парсятся тем вместе с mlqh. Используются для синхронизации с серверами
    Apple.
    """
    MAGIC = b'stsh'

    def __init__(self, data: bytes):
        super().__init__()
        if len(data) < 8 or data[:4] != self.MAGIC:
            raise ValueError('invalid stsh block')
        self.raw = bytes(data)
        self.header_len = struct.unpack_from('<I', data, 4)[0]
        if not 8 <= self.header_len <= len(data):
            raise ValueError('invalid stsh header length')
        self.total_len = struct.unpack_from('<I', data, 8)[0] if self.header_len >= 12 else None
        self.child_count = struct.unpack_from('<I', data, 12)[0] if self.header_len >= 16 else None
        self.unknown_header = data[16:self.header_len] if self.header_len >= 16 else b''
        self.inner_sections: list[MHOH] = []
        pos = self.header_len
        for _ in range(self.child_count or 0):
            if pos + 16 > len(data) or data[pos:pos + 4] != MHOH.MAGIC:
                raise ValueError(f'stsh: missing or truncated mhoh at {pos}')
            size = struct.unpack_from('<I', data, pos + 8)[0]
            header_len = struct.unpack_from('<I', data, pos + 4)[0]
            if not 16 <= header_len <= size or pos + size > len(data):
                raise ValueError('stsh: invalid mhoh lengths')
            self.inner_sections.append(MHOH(data[pos:pos + size], pos))
            pos += size
        self.section_end = pos

    def verify(self):
        if self.child_count is not None and self.child_count != len(self.inner_sections):
            raise ValueError('stsh: child count mismatch')
        if self.section_end != len(self.raw):
            raise ValueError('stsh: unexplained payload')
        self.verify_inner()

    @property
    def dump(self):
        return self.raw[:self.header_len] + b''.join(child.dump for child in self.inner_sections)
