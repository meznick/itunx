import struct

from app import MHOH_TYPES, TEXT_MHOH_TYPES, TEXT_ENCODINGS
from app.sections.base import BaseSection
from app.sections.playlist_metadata import playlist_metadata_fields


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

        self.playlist_fields = playlist_metadata_fields(self.type, self.raw[self.header_len:])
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
