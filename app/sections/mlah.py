import struct

from app.sections.base import BaseSection
from app.sections.miah import MIAH


class MLAH(BaseSection):
    """
    [Master "List of Albums" Header]
    Секция альбомов ``mlah`` (msdh subtype 9).
    Заголовок списка: magic, header_len, число записей, неизвестный u32;
    резерв 0x10..header_len.
    Содержит записи miah, идущие подряд (не фиксированной длины).
    """

    MAGIC = b"mlah"

    OFF_MAGIC = 0x00
    OFF_HEADER_LEN = 0x04
    OFF_ITEM_COUNT = 0x08
    OFF_UNKNOWN_0C = 0x0C   # 1: seems that this one is not unknown, it's just
                            # reserved / padding filled by 0.
                            # if it's not than at least need to rename to match project's
                            # unknown static offset naming convention
    def __init__(self, raw_data: bytes):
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
        self.records: list[MIAH] = []
        off = self.header_len
        while off + 16 <= len(self.raw) and self.raw.startswith(MIAH.MAGIC, off):
            el = MIAH(self.raw, off)
            self.records.append(el)
            if el.total_len <= 0:
                break
            off += el.total_len
        # Смещение, где остановился обход; verify() проверяет, что записи
        # покрывают payload ровно (без хвоста и без ранней остановки).
        self.records_end = off

    def verify(self) -> None:
        """Проверить внутренние инварианты блока.

        Сериализованный payload не меняет размер, число записей из шапки
        @+8 равно числу пройденных записей (в живой библиотеке 629 = 629,
        как и ``album_count`` конверта), записи покрывают payload ровно;
        каскад в ``MIAH.verify``. Raises ``ValueError`` на первом
        расхождении.
        """
        if len(self.payload) != len(self.raw):
            raise ValueError(
                f"mlah payload serialized to {len(self.payload)} != "
                f"{len(self.raw)}"
            )
        if self.item_count != len(self.records):
            raise ValueError(
                f"mlah item count {self.item_count} != "
                f"{len(self.records)} walked records"
            )
        if self.records_end != len(self.raw):
            raise ValueError(
                f"mlah records end at 0x{self.records_end:X}, "
                f"payload ends at 0x{len(self.raw):X}"
            )
        for rec in self.records:
            rec.verify()

    @property
    def payload(self) -> bytes:
        """Сериализовать блок, патча известные поля шапки.

        Неизученные байты шапки копируются из ``self.raw``, поля шапки
        перепаковываются из текущих значений атрибутов; записи
        сериализуются через ``MIAH.payload`` (правки их шапок попадают на
        запись). Правка строк miah изменила бы размер секции и
        ``total_len`` у msdh и здесь не поддерживается.
        """
        head = bytearray(self.raw[:self.header_len])
        head[self.OFF_MAGIC:self.OFF_MAGIC + 4] = self.MAGIC
        struct.pack_into("<I", head, self.OFF_HEADER_LEN, self.header_len)
        struct.pack_into("<I", head, self.OFF_ITEM_COUNT, self.item_count)
        struct.pack_into("<I", head, self.OFF_UNKNOWN_0C, self.unknown_0C)
        return bytes(head) + b"".join(rec.payload for rec in self.records)

    def __repr__(self):
        return (
            "MLAH("
            f"header_len=0x{self.header_len:X}, "
            f"items={self.item_count}, "
            f"records={len(self.records)}"
            ")"
        )
