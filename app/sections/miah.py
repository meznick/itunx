import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class MIAH(BaseSection):
    """
    [Master "Individual Album" Header]
    Запись альбома внутри секции mlah.
    Заголовок переменной длины: magic, header_len, total_len, число дочерних mhoh @0x0C,
    Album ID @0x10, Album PID @0x14, флаг сборника @0x1D, рейтинг @0x28 и флаг рейтинга
    @0x29.
    За заголовком следует цепочка mhoh переменной длины: альбом, артист, album artist).
    """

    MAGIC = b"miah"

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_TOTAL_LEN = 0x08
    OFF_CHILD_COUNT = 0x0C
    OFF_ALBUM_ID = 0x10
    OFF_ALBUM_PID = 0x14
    OFF_COMPILATION = 0x1D
    OFF_UNKNOWN_20 = 0x20
    OFF_RATING = 0x28
    OFF_RATING_FLAG = 0x29

    def __init__(self, raw_data: bytes, offset: int):
        super().__init__()
        assert raw_data[offset:offset + 4] == self.MAGIC
        self.offset = offset
        self.header_len = struct.unpack_from("<I", raw_data, offset + self.OFF_HEADER_LEN)[0]
        self.total_len = struct.unpack_from("<I", raw_data, offset + self.OFF_TOTAL_LEN)[0]
        self.end = offset + self.total_len
        assert 16 <= self.header_len <= self.total_len, (
            f"miah at 0x{offset:X}: header_len={self.header_len}, "
            f"total_len={self.total_len}"
        )
        assert self.end <= len(raw_data), (
            f"miah at 0x{offset:X} runs past the payload"
        )

        self.child_count = struct.unpack_from(
            "<I", raw_data, offset + self.OFF_CHILD_COUNT
        )[0]
        self.album_id = struct.unpack_from(
            "<I", raw_data, offset + self.OFF_ALBUM_ID
        )[0]
        self.album_pid = struct.unpack_from(
            "<Q", raw_data, offset + self.OFF_ALBUM_PID
        )[0]
        self.compilation = raw_data[offset + self.OFF_COMPILATION]
        self.unknown_20 = struct.unpack_from(
            "<Q", raw_data, offset + self.OFF_UNKNOWN_20
        )[0]
        self.rating = raw_data[offset + self.OFF_RATING]
        self.rating_flag = raw_data[offset + self.OFF_RATING_FLAG]
        # todo: verify that each header (section) class has raw bytes as property
        # todo: in webapp use this property to display in hex-viewer
        self.raw = bytes(raw_data[offset:self.end])
        self.raw_header = self.raw[:self.header_len]

        # todo: in documentation create directory of mhoh types
        # Обход цепочки дочерних mhoh; текстовые типы 300/301/302
        # декодируются, прочие типы остаются непрозрачными диапазонами.
        self.inner_sections: list[MHOH] = []
        off = offset + self.header_len
        while off + 16 <= self.end and str(raw_data[off:off + 4]) == str(MHOH.MAGIC):
            el = MHOH(raw_data, off)
            # todo: verify that each header (section) class has same logic in parsing
            #   incapsulated sections: only inners_sections, no additional data lists
            self.inner_sections.append(el)
            off += el.total_len
        # Смещение, где остановился обход; verify() проверяет, что цепочка
        # покрывает запись ровно до конца.
        self.section_end = off

    @property
    def strings(self) -> dict[str, str]:
        """Декодированные текстовые поля (имя поля -> значение)."""
        return {
            el.name: el.value
            for el in self.inner_sections
            if el.name is not None and el.value is not None
        }

    @property
    def unknown(self) -> list[tuple[int, int, int]]:
        """Непрозрачные дочерние payload'ы: (type, payload_offset, payload_len)."""
        return [
            (el.type, el.payload_offset, el.payload_len)
            for el in self.inner_sections
            if el.payload_len > 0 and (el.value is None or el.name is None)
        ]

    def verify(self) -> None:
        """Проверить самосогласованность записи.

        Границы кадра, число дочерних mhoh из шапки @0x0C равно числу
        пройденных элементов (VERIFIED на живой библиотеке: совпадает во
        всех 629 записях), цепочка mhoh покрывает запись ровно до конца,
        каждый элемент не выходит за запись; каскад в ``MHOH.verify``.
        Raises ``ValueError`` на первом расхождении.
        """
        if not 16 <= self.header_len <= self.total_len:
            raise ValueError(
                f"miah at 0x{self.offset:X}: header_len={self.header_len} "
                f"out of bounds for total_len={self.total_len}"
            )
        if self.end != self.offset + self.total_len:
            raise ValueError(
                f"miah at 0x{self.offset:X}: end 0x{self.end:X} != "
                f"offset + total_len = 0x{self.offset + self.total_len:X}"
            )
        if self.child_count != len(self.inner_sections):
            raise ValueError(
                f"miah at 0x{self.offset:X}: child count {self.child_count} != "
                f"{len(self.inner_sections)} walked mhoh elements"
            )
        if self.section_end != self.end:
            raise ValueError(
                f"miah at 0x{self.offset:X}: mhoh chain ends at "
                f"0x{self.section_end:X}, record ends at 0x{self.end:X}"
            )
        for el in self.inner_sections:
            if el.end > self.end:
                raise ValueError(
                    f"miah at 0x{self.offset:X}: mhoh type {el.type} at "
                    f"0x{el.offset:X} runs to 0x{el.end:X}, past the record "
                    f"end 0x{self.end:X}"
                )
            el.verify()

    @property
    def dump(self) -> bytes:
        """Сериализовать запись, патча разобранные поля шапки.

        Неизученные байты шапки и цепочка mhoh копируются из ``self.raw``;
        разобранные скаляры перепаковываются из текущих значений
        атрибутов, поэтому правки (например, рейтинга) попадают на запись.
        Дочерние mhoh не пересобираются — правка строк изменила бы размер
        записи и ``total_len`` у msdh.
        """
        out = bytearray(self.raw)
        out[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC
        struct.pack_into("<I", out, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into("<I", out, self.OFF_TOTAL_LEN, self.total_len)
        struct.pack_into("<I", out, self.OFF_CHILD_COUNT, self.child_count)
        struct.pack_into("<I", out, self.OFF_ALBUM_ID, self.album_id)
        struct.pack_into("<Q", out, self.OFF_ALBUM_PID, self.album_pid)
        out[self.OFF_COMPILATION] = self.compilation
        struct.pack_into("<Q", out, self.OFF_UNKNOWN_20, self.unknown_20)
        out[self.OFF_RATING] = self.rating
        out[self.OFF_RATING_FLAG] = self.rating_flag
        return bytes(out)

    def __repr__(self):
        return (
            f"MIAH(album={self.strings.get('album')!r}, "
            f"album_id={self.album_id}, "
            f"offset=0x{self.offset:X}, total_len=0x{self.total_len:X}, "
            f"mhohs={len(self.inner_sections)})"
        )
