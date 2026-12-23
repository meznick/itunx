"""Запись mprh."""
import struct

from app.sections.base import BaseSection


class MPRH(BaseSection):
    MAGIC: bytes = b'mprh'

    def __init__(self, data: bytes, offset: int = 0):
        super().__init__()
        if len(data) < 8 or data[:4] != self.MAGIC:
            raise ValueError('invalid mprh record')
        self.offset = offset
        self.magic = self.MAGIC
        self.raw = bytes(data)
        self.header_len = struct.unpack_from('<I', data, 4)[0]
        self.total_len = len(data)
        if not 8 <= self.header_len <= self.total_len:
            raise ValueError('mprh: invalid header length')
        self.timestamp = struct.unpack_from('<I', data, 8)[0] if self.header_len >= 12 else None
        self.counter = struct.unpack_from('<I', data, 12)[0] if self.header_len >= 16 else None
        self.handler_id = struct.unpack_from('<Q', data, 16)[0] if self.header_len >= 24 else None

    def verify(self):
        if self.header_len != len(self.raw):
            raise ValueError('mprh: unexplained payload')
