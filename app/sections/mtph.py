"""Запись mtph."""
import struct

from app.sections.base import BaseSection


class MTPH(BaseSection):
    MAGIC: bytes = b'mtph'

    def __init__(self, data: bytes, offset: int = 0):
        super().__init__()
        if len(data) < 12 or data[:4] != self.MAGIC:
            raise ValueError('invalid mtph record')
        self.offset = offset
        self.magic = self.MAGIC
        self.raw = bytes(data)
        self.header_len = struct.unpack_from('<I', data, 4)[0]
        self.total_len = len(data)
        if not 12 <= self.header_len <= self.total_len:
            raise ValueError('mtph: invalid header length')
        if struct.unpack_from('<I', data, 8)[0] != len(data):
            raise ValueError('mtph: invalid total length')
        self.item_id = struct.unpack_from('<I', data, 16)[0] if self.header_len >= 20 else None
        self.order_index = struct.unpack_from('<I', data, 32)[0] if self.header_len >= 36 else None
        self.item_guid = struct.unpack_from('<Q', data, 68)[0] if self.header_len >= 76 else None
        self.track_id = struct.unpack_from('<I', data, 24)[0] if self.header_len >= 28 else None

    def verify(self):
        if self.header_len != len(self.raw):
            raise ValueError('mtph: unexplained payload')
