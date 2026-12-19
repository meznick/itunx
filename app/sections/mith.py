import struct

from app import MITH_FIELDS, MITH_BY_NAME
from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class MITH(BaseSection):
    """
    One mith track record: fixed-header scalars plus mhoh children.

    fields holds every MITH_FIELDS value, strings the decoded
    text mhoh elements and unknown the (type, payload_offset,
    payload_len) ranges of elements that do not follow the verified text
    layout. values is the merged scalar+text dict. All offsets are
    absolute in the decrypted body.
    """

    MAGIC = b"mith"

    def __init__(self, raw_data: bytes, offset: int = 0):
        """Разобрать запись mith из её байтов (буфер начинается с магии).

        offset — абсолютное смещение записи в расшифрованном теле: от него
        считаются все наружу отдаваемые смещения и адреса потомков.
        """
        super().__init__()
        assert raw_data[:4] == self.MAGIC
        self.offset = offset
        self.header_len = struct.unpack_from("<I", raw_data, 4)[0]
        self.total_len = struct.unpack_from("<I", raw_data, 8)[0]
        self.end = offset + self.total_len
        assert 16 <= self.header_len <= self.total_len, (
            f"mith at 0x{self.offset:X}: header_len={self.header_len}, "
            f"total_len={self.total_len}"
        )
        assert self.total_len <= len(raw_data), (
            f"mith at 0x{self.offset:X} runs past the body"
        )
        self._raw = bytes(raw_data[:self.total_len])

        for spec in MITH_FIELDS:
            if spec.offset + spec.width > self.header_len:
                raise ValueError(
                    f"mith at 0x{self.offset:X}: field {spec.name} at "
                    f"0x{spec.offset:X} does not fit the "
                    f"0x{self.header_len:X}-byte header"
                )
        self.fields = {
            spec.name: struct.unpack_from(spec.fmt, raw_data, spec.offset)[0]
            for spec in MITH_FIELDS
        }

        self.inner_sections: list[MHOH] = []
        self.strings: dict[str, str] = {}
        self.unknown: list[tuple[int, int, int]] = []
        off = self.header_len
        while off + 16 <= self.total_len and raw_data[off:off + 4] == MHOH.MAGIC:
            total = struct.unpack_from("<I", raw_data, off + 8)[0]
            if total <= 0:
                raise ValueError(
                    f"mith at 0x{self.offset:X}: mhoh child at +0x{off:X} "
                    f"has total_len {total} <= 0"
                )
            if off + total > self.total_len:
                raise ValueError(
                    f"mith at 0x{self.offset:X}: mhoh child at +0x{off:X} "
                    f"runs to +0x{off + total:X}, past the record end "
                    f"+0x{self.total_len:X}"
                )
            el = MHOH(raw_data[off:off + total], offset + off)
            self.inner_sections.append(el)
            if el.value is not None and el.name is not None:
                self.strings[el.name] = el.value
            elif el.payload_len > 0:
                self.unknown.append((el.type, el.payload_offset, el.payload_len))
            off += total
        # Offset where the walk stopped; verify() checks the chain covers
        # the record exactly.
        self.section_end = offset + off

        self.values = {**self.fields, **self.strings}

    def verify(self) -> None:
        """Проверить собственные инварианты записи.

        Длины кадра согласованы, сохранённые байты записи имеют длину
        total_len, поля фиксированного заголовка помещаются в него,
        цепочка mhoh покрывает запись ровно до конца (у mith есть total_len,
        поэтому это его собственный инвариант кадра). Каскад в
        MHOH.verify. Raises ValueError на первом расхождении.
        """
        if not 16 <= self.header_len <= self.total_len:
            raise ValueError(
                f"mith at 0x{self.offset:X}: header_len={self.header_len} "
                f"out of bounds for total_len={self.total_len}"
            )
        if len(self.raw) != self.total_len:
            raise ValueError(
                f"mith at 0x{self.offset:X}: raw record {len(self.raw)} bytes "
                f"!= total_len {self.total_len}"
            )
        if self.end != self.offset + self.total_len:
            raise ValueError(
                f"mith at 0x{self.offset:X}: end 0x{self.end:X} != "
                f"offset + total_len = 0x{self.offset + self.total_len:X}"
            )
        for spec in MITH_FIELDS:
            if spec.offset + spec.width > self.header_len:
                raise ValueError(
                    f"mith at 0x{self.offset:X}: field {spec.name} at "
                    f"0x{spec.offset:X} does not fit the 0x{self.header_len:X}-byte "
                    f"header"
                )
        if self.section_end != self.end:
            raise ValueError(
                f"mith at 0x{self.offset:X}: mhoh chain ends at "
                f"0x{self.section_end:X}, record ends at 0x{self.end:X}"
            )
        self.verify_inner()

    def field_range(self, name: str) -> tuple[int, int] | None:
        """Absolute (offset, length) of a scalar field or text element."""
        spec = MITH_BY_NAME.get(name)
        if spec is not None:
            return self.offset + spec.offset, spec.width
        for el in self.inner_sections:
            if el.name == name and el.value is not None and el.data_offset is not None:
                return el.data_offset, el.data_len
        return None

    def __repr__(self):
        return (
            f"MITH(id={self.fields.get('track_id')}, "
            f"name={self.strings.get('name')!r}, "
            f"offset=0x{self.offset:X}, total_len=0x{self.total_len:X}, "
            f"mhohs={len(self.inner_sections)})"
        )
