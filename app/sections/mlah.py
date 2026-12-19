import struct

from app.sections.base import BaseSection
from app.sections.miah import MIAH


class MLAH(BaseSection):
    """
    [Master "List of Albums" Header]
    Секция альбомов mlah (msdh subtype 9).
    Заголовок списка: magic, header_len, число записей, неизвестный u32;
    резерв 0x10..header_len.
    Содержит записи miah, идущие подряд (не фиксированной длины).
    """

    MAGIC = b"mlah"

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_ITEM_COUNT = 0x08
    OFF_UNKNOWN_0C = 0x0C

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < 16:
            raise ValueError(f"mlah block too short: {len(raw_data)} bytes")
        self.raw = bytes(raw_data)

        if self.raw[self.OFF_MAGIC:self.OFF_MAGIC + 4] != self.MAGIC:
            raise ValueError(f"not an mlah block: {self.raw[:4]!r}")

        self.header_len = struct.unpack_from("<I", self.raw, self.OFF_HEADER_LEN)[0]
        if not 16 <= self.header_len <= len(self.raw):
            raise ValueError(
                f"mlah header length {self.header_len} out of bounds "
                f"(block is {len(self.raw)} bytes)"
            )

        self.item_count = struct.unpack_from("<I", self.raw, self.OFF_ITEM_COUNT)[0]
        self.unknown_0C = struct.unpack_from("<I", self.raw, self.OFF_UNKNOWN_0C)[0]

        # Обход записей с переменной длиной miah
        self.inner_sections: list[MIAH] = []
        off = self.header_len
        while off + 16 <= len(self.raw) and self.raw.startswith(MIAH.MAGIC, off):
            total = struct.unpack_from("<I", self.raw, off + 8)[0]
            el = MIAH(self.raw[off:off + total], off)
            self.inner_sections.append(el)
            if el.total_len <= 0:
                break
            off += el.total_len

    def verify(self) -> None:
        """Проверить собственные инварианты блока.

        Число записей из заголовка @+8 равно числу пройденных записей (в живой
        библиотеке 629 = 629, как и album_count конверта); каскад в
        MIAH.verify. Покрытие payload проверяет MSDH.verify по
        total_len (у mlah нет собственного поля полной длины). Raises
        ValueError на первом расхождении.
        """
        if self.item_count != len(self.inner_sections):
            raise ValueError(
                f"mlah item count {self.item_count} != "
                f"{len(self.inner_sections)} walked records"
            )
        self.verify_inner()

    @property
    def dump(self) -> bytes:
        """Сериализовать блок, патча известные поля заголовка.

        Неизученные байты заголовка копируются из self.raw, поля заголовка
        перепаковываются из текущих значений атрибутов; записи
        сериализуются через MIAH.dump. Правка строк miah изменила бы размер секции и
        total_len у msdh и здесь не поддерживается.
        """
        head = bytearray(self.raw[:self.header_len])
        head[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC
        struct.pack_into("<I", head, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into("<I", head, self.OFF_ITEM_COUNT, self.item_count)
        struct.pack_into("<I", head, self.OFF_UNKNOWN_0C, self.unknown_0C)
        return bytes(head) + b"".join(rec.dump for rec in self.inner_sections)

    def __repr__(self):
        return (
            "MLAH("
            f"header_len=0x{self.header_len:X}, "
            f"items={self.item_count}, "
            f"records={len(self.inner_sections)}"
            ")"
        )
