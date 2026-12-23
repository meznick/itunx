import struct

from app import MHOH_TYPES, TEXT_MHOH_TYPES, TEXT_ENCODINGS
from app.sections.base import BaseSection


class MHOH(BaseSection):
    """One mhoh element: a typed child of a mith/miph record.

    The first 16 bytes are the common header (magic, header length, total
    length, type). Text types (TEXT_MHOH_TYPES) carry an encoding and a
    byte length after the header, then 8 zero bytes and the payload; all
    other types keep their payload opaque — value stays None and
    payload_offset/payload_len expose the bytes for inspection.
    Offsets are absolute in the decrypted body.
    """

    MAGIC: bytes = b"mhoh"
    OFF_HEADER_LEN = 0x04
    OFF_TOTAL_LEN = 0x08
    OFF_TYPE = 0x0C

    def __init__(self, raw_data: bytes, offset: int = 0):
        """Разобрать элемент mhoh из его байтов (буфер начинается с магии).

        offset — адрес элемента в адресном пространстве родителя (у mith —
        абсолютный в теле): от него считаются все наружу отдаваемые смещения.
        """
        super().__init__()
        assert raw_data[:4] == self.MAGIC
        self.offset = offset
        self.header_len = struct.unpack_from("<I", raw_data, self.OFF_HEADER_LEN)[0]
        self.total_len = struct.unpack_from("<I", raw_data, self.OFF_TOTAL_LEN)[0]
        self.end = offset + self.total_len
        assert 16 <= self.header_len <= self.total_len, (
            f"mhoh at 0x{self.offset:X}: header_len={self.header_len}, "
            f"total_len={self.total_len}"
        )
        assert self.total_len <= len(raw_data), (
            f"mhoh at 0x{self.offset:X} runs past the body"
        )
        self._raw = bytes(raw_data[:self.total_len])

        self.type = struct.unpack_from("<I", raw_data, self.OFF_TYPE)[0]
        self.name = MHOH_TYPES.get(self.type)
        self.payload_offset = offset + self.header_len
        self.payload_len = self.total_len - self.header_len

        self.playlist_fields = self._playlist_metadata_fields()
        self.encoding = None
        self.data_offset = None
        self.data_len = 0
        self.value = None
        if self.type in TEXT_MHOH_TYPES:
            self.encoding = struct.unpack_from("<I", raw_data, self.header_len)[0]
            self.data_len = struct.unpack_from("<I", raw_data, self.header_len + 4)[0]
            data_start = self.header_len + 16
            self.data_offset = offset + data_start
            # Clamp the read to the element: a malformed length must not
            # bleed into the next record.
            stop = min(data_start + self.data_len, self.total_len)
            raw = raw_data[data_start:stop]
            self.value = raw.decode(
                TEXT_ENCODINGS.get(self.encoding, "utf-8"), "replace"
            )

    def _playlist_metadata_fields(self) -> list[dict]:
        """Поля mhoh плейлистов со смещениями относительно payload."""
        kind = self.type
        data = self.raw[self.header_len:]
        fields = []

        def add(label, pos, fmt, unknown=False):
            length = struct.calcsize(fmt)
            if pos + length <= len(data):
                value = struct.unpack_from(fmt, data, pos)[0]
                fields.append({'label': label, 'value': value, 'offset': pos,
                               'length': length, 'unknown': unknown})

        if kind == 102:
            for label, pos in (('Flag A (unknown)', 0), ('Flag B (unknown)', 1),
                               ('Live updating', 2), ('Selection enum (unknown)', 3)):
                add(label, pos, 'B', pos != 2)
            for label, pos, unknown in (('Value +0x04 (unknown)', 4, True),
                                        ('Limit', 8, False),
                                        ('Selection method (unknown)', 16, True)):
                add(label, pos, '>I', unknown)
        elif kind == 105 and len(data) >= 20:
            add('Group ID', 0, '<I', True)
            for pos in (4, 5, 6):
                add(f'Byte +0x{pos:02X} (unknown)', pos, 'B', True)
            add('Value +0x08 (unknown)', 8, '<I', True)
            add('Byte +0x0B (part of +0x08)', 11, 'B', True)
            add('Entry count', 12, '<I')
            add('Selected entry index', 16, '<I')
            count = struct.unpack_from('<I', data, 12)[0]
            for i in range(min(count, 100, (len(data) - 20) // 12)):
                pos = 20 + i * 12
                add(f'Entry {i + 1} · byte 0 (unknown)', pos, 'B', True)
                add(f'Entry {i + 1} · byte 1 (unknown)', pos + 1, 'B', True)
                add(f'Entry {i + 1} · scaled value (unknown)', pos + 2, '<H', True)
                add(f'Entry {i + 1} · ID (unknown)', pos + 4, '<I', True)
                add(f'Entry {i + 1} · tail (unknown)', pos + 8, '<I', True)
        elif kind == 108 and len(data) >= 2:
            add('Array count', 0, '<H')
            count = struct.unpack_from('<H', data, 0)[0]
            for i in range(min(count, 16, (len(data) - 2) // 4)):
                add(f'Array value {i + 1} (unknown)', 2 + i * 4, '<I', True)
        return fields

    def verify(self) -> None:
        """Check the element's self-consistency.

        The stored lengths must agree with each other, the stored raw
        bytes must have the total_len length, and a text
        element's declared data length must fit inside the element — the
        parse-time decode clamps a malformed length instead of failing, so
        this is where the overrun gets flagged. Raises ValueError on
        the first mismatch.
        """
        if not 16 <= self.header_len <= self.total_len:
            raise ValueError(
                f"mhoh at 0x{self.offset:X}: header_len={self.header_len} "
                f"out of bounds for total_len={self.total_len}"
            )
        if len(self.raw) != self.total_len:
            raise ValueError(
                f"mhoh at 0x{self.offset:X}: raw element {len(self.raw)} bytes "
                f"!= total_len {self.total_len}"
            )
        if self.end != self.offset + self.total_len:
            raise ValueError(
                f"mhoh at 0x{self.offset:X}: end 0x{self.end:X} != "
                f"offset + total_len = 0x{self.offset + self.total_len:X}"
            )
        if self.payload_offset != self.offset + self.header_len:
            raise ValueError(
                f"mhoh at 0x{self.offset:X}: payload_offset 0x{self.payload_offset:X} "
                f"!= offset + header_len = 0x{self.offset + self.header_len:X}"
            )
        if self.payload_len != self.total_len - self.header_len:
            raise ValueError(
                f"mhoh at 0x{self.offset:X}: payload_len {self.payload_len} != "
                f"total_len - header_len = {self.total_len - self.header_len}"
            )
        if self.data_offset is not None:
            if self.data_offset != self.payload_offset + 16:
                raise ValueError(
                    f"mhoh at 0x{self.offset:X}: text data at "
                    f"0x{self.data_offset:X} != payload + 16 = "
                    f"0x{self.payload_offset + 16:X}"
                )
            if self.data_offset + self.data_len > self.end:
                raise ValueError(
                    f"mhoh at 0x{self.offset:X}: text data length "
                    f"{self.data_len} runs 0x{self.data_offset + self.data_len:X} "
                    f"past the element end 0x{self.end:X}"
                )

    def __repr__(self):
        return (
            f"MHOH({self.name or f'type_{self.type}'!r}, "
            f"offset=0x{self.offset:X}, type={self.type}, "
            f"header_len=0x{self.header_len:X}, total_len=0x{self.total_len:X}, "
            f"value={self.value!r})"
        )
