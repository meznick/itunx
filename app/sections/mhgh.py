import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH


class MHGH(BaseSection):
    """Блок mhgh: информация о библиотеке и путь медиатеки.

    Открывается заголовком переменной длины (little-endian: magic, header_len,
    число потомков, один неизвестный u32, затем резерв до header_len),
    за ней идут записи mhoh с 24-байтовыми заголовками (стандартный
    заголовок mhoh — 16). Типы записей: 503, 508, 511, 514 и 517. 508
    следует обычной раскладке enc/slen/8 нулей и декодируется MHOH
    (есть в TEXT_MHOH_TYPES); 511 (путь медиатеки) — голая строка
    UTF-16LE без enc/slen; 503/514/517 — непрозрачные бинарные payload'ы.
    """

    MAGIC = b"mhgh"

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_CHILD_COUNT = 0x08
    OFF_UNKNOWN_0C = 0x0C
    # Резерв между 0x10 и header_len сохраняется байт-в-байт;
    # его семантика неизвестна.

    # Типы записей блока mhgh. 511 — проверенный путь
    # медиатеки (UNC); 514 начинается с <?xml plist; 517 16-байтовый блоб,
    # 508 декодируется в отображаемое имя библиотеки
    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < 16:
            raise ValueError(f"mhgh block too short: {len(raw_data)} bytes")
        self.raw = bytes(raw_data)

        if self.raw[self.OFF_MAGIC:self.OFF_MAGIC + 4] != self.MAGIC:
            raise ValueError(f"not an mhgh block: {self.raw[:4]!r}")

        self.header_len = struct.unpack_from("<I", self.raw, self.OFF_HEADER_LEN)[0]
        if not 16 <= self.header_len <= len(self.raw):
            raise ValueError(
                f"mhgh header length {self.header_len} out of bounds "
                f"(block is {len(self.raw)} bytes)"
            )

        self.child_count = struct.unpack_from(
            "<I", self.raw, self.OFF_CHILD_COUNT
        )[0]
        self.unknown_0C = struct.unpack_from("<I", self.raw, self.OFF_UNKNOWN_0C)[0]

        # Обход записей mhoh. MHOH разбирает фрейм и декодирует текстовые
        # типы (508 — через TEXT_MHOH_TYPES), payload остальных типов
        # остаётся непрозрачным.
        self.inner_sections: list[MHOH] = []
        off = self.header_len
        while off + 16 <= len(self.raw) and self.raw.startswith(MHOH.MAGIC, off):
            total = struct.unpack_from("<I", self.raw, off + 8)[0]
            el = MHOH(self.raw[off:off + total], off)
            self.inner_sections.append(el)
            if el.total_len <= 0:
                break
            off += el.total_len

    def verify(self) -> None:
        """Проверить собственные инварианты блока.

        Число записей из оффсета @+8 равно числу пройденных записей (в нашей
        версии iTunes это счётчик; каскад в
        MHOH.verify. Покрытие payload проверяет MSDH.verify по
        total_len (у mhgh нет собственного поля полной длины).
        Raises ValueError на первом расхождении.
        """
        if self.child_count != len(self.inner_sections):
            raise ValueError(
                f"mhgh child count {self.child_count} != "
                f"{len(self.inner_sections)} walked entries"
            )
        self.verify_inner()

    @property
    def media_folder(self) -> str | None:
        """Путь медиатеки типа 511 (UNC) или None, если поля нет."""
        for el in self.inner_sections:
            if el.type == 511:
                # Голая строка UTF-16LE, без enc/slen (VERIFIED: UNC-путь
                # медиатеки, сверен с XML "Music Folder").
                stop = min(el.end, len(self.raw))
                return self.raw[el.payload_offset:stop].decode(
                    "utf-16-le", "replace"
                ).rstrip("\x00")
        return None

    @property
    def library_name(self) -> str | None:
        """Строка типа 508; читается как отображаемое имя библиотеки, но
        семантика пока не верифицирована."""
        for el in self.inner_sections:
            if el.type == 508:
                return el.value
        return None

    @property
    def dump(self) -> bytes:
        """Сериализовать блок, патча известные поля заголовка.

        Неизученные байты и резерв заголовка копируются из self.raw, поля
        заголовка перепаковываются little-endian из текущих значений
        атрибутов; записи сериализуются через MHOH.dump (их байты не
        пересобираются — правка изменила бы размер секции и total_len
        у msdh). Хвост после последней записи в дамп не попадает.
        """
        head = bytearray(self.raw[:self.header_len])
        head[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC
        struct.pack_into("<I", head, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into("<I", head, self.OFF_CHILD_COUNT, self.child_count)
        struct.pack_into("<I", head, self.OFF_UNKNOWN_0C, self.unknown_0C)
        return bytes(head) + b"".join(el.dump for el in self.inner_sections)

    def __repr__(self):
        return (
            "MHGH("
            f"header_len=0x{self.header_len:X}, "
            f"children={self.child_count}, "
            f"entries={len(self.inner_sections)}, "
            f"media_folder={self.media_folder!r}"
            ")"
        )
