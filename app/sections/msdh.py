import struct

from typing import TYPE_CHECKING

from app.sections.base import BaseSection
from app.sections.mlph import MLPH
from app.sections.mlsh import MLSH
from app.sections.mlrh import MLRH
from app.sections.stsh import STSH
from app.sections.mhgh import MHGH
from app.sections.mfdh import MFDH
from app.sections.mlah import MLAH
from app.sections.mlih import MLIH
from app.sections.mlqh import MLQH
from app.sections.mlth import MLTH
from app.sections.raw import Raw

if TYPE_CHECKING:
    # Annotations only; a runtime import would cycle (parser imports msdh).
    from app.parser import ITLHeader


class MSDH(BaseSection):
    MAGIC = b"msdh"

    # Section subtype -> child magic. Subtypes 1 and 13 are both mlth
    # (the main and the purchased track lists), 2 and 14 both mlph.
    SUBTYPES = {
        16: "mfdh", 12: "mhgh", 9: "mlah", 11: "mlih",
        1: "mlth", 13: "mlth", 20: "mlqh", 23: "stsh",
        2: "mlph", 14: "mlph", 21: "mlsh",
        19: "raw_xml", 4: "raw_file", 15: "mlrh",
    }
    # Raw subtypes hold payload bytes instead of a child section magic.
    RAW_SUBTYPES = {4, 19}

    def __init__(self, raw_data: bytes, offset: int):
        """Разобрать секцию msdh из её байтов (буфер начинается с магии).

        offset — абсолютное смещение секции в расшифрованном теле: от него
        считаются абсолютные смещения записей и потомков.
        """
        super().__init__()
        assert raw_data[:4] == self.MAGIC
        self.offset = offset
        self.header_len = struct.unpack_from("<I", raw_data, 4)[0]
        self.total_len = struct.unpack_from("<I", raw_data, 8)[0]
        self.subtype = struct.unpack_from("<I", raw_data, 12)[0]

        assert 16 <= self.header_len <= self.total_len
        self.end = offset + self.total_len
        assert self.total_len <= len(raw_data)

        self._raw = raw_data[:self.header_len]
        self.kind = self.SUBTYPES.get(self.subtype, f"unknown_{self.subtype}")
        payload = raw_data[self.header_len:self.total_len]
        self.child = None if self.subtype in self.RAW_SUBTYPES else payload[:4]

        # Секция хранит только собственные байты: заголовок в _raw,
        # payload — в контейнере дочерней секции (inner_sections[0].raw).
        self._item_offsets: list[int] | None = None
        if self.subtype in (1, 13):
            self._inner_sections = [MLTH(payload, offset + self.header_len)]
        elif self.subtype == 16:
            self._inner_sections = [MFDH(payload)]
        elif self.subtype == 12:
            self._inner_sections = [MHGH(payload)]
        elif self.subtype == 9:
            self._inner_sections = [MLAH(payload)]
        elif self.subtype == 11:
            self._inner_sections = [MLIH(payload)]
        elif self.subtype == 20:
            self._inner_sections = [MLQH(payload)]
        elif self.subtype in (2, 14):
            self._inner_sections = [MLPH(payload)]
        elif self.subtype == 21:
            self._inner_sections = [MLSH(payload)]
        elif self.subtype == 15:
            self._inner_sections = [MLRH(payload)]
        elif self.subtype == 23:
            self._inner_sections = [STSH(payload)]
        else:
            self._inner_sections = [Raw(payload)]

    @property
    def child_header_len(self) -> int | None:
        """
        Method for webapp (to refactor or remove later).
        Header length of the child block (mlth/mlph/...), None for raw.
        """
        if self.child is None:
            return None
        return struct.unpack_from("<I", self.inner_sections[0].raw, 4)[0]

    @property
    def item_count(self) -> int | None:
        """
        Method for webapp (to refactor or remove later).
        Item count from the child header (+8) for mlth/mlph sections.
        """
        if self.kind not in ("mlth", "mlph") or self.child is None:
            return None
        child = self.inner_sections[0]
        if isinstance(child, MLTH):
            return child.item_count
        return struct.unpack_from("<I", child.raw, 8)[0]

    @property
    def _payload(self) -> bytes:
        """Собственные байты payload секции из контейнера дочерней секции."""
        return self.inner_sections[0].raw

    def _record_offsets(self) -> list[int]:
        """Локальные смещения записей miph в пока неразобранном mlph."""
        if self.kind != "mlph" or self.child is None:
            return []
        if self._item_offsets is None:
            payload = self._payload
            off = struct.unpack_from("<I", payload, 4)[0]
            count = struct.unpack_from("<I", payload, 8)[0]
            offsets = []
            for _ in range(count):
                if payload[off:off + 4] != b"miph":
                    break
                offsets.append(off)
                off += struct.unpack_from("<I", payload, off + 8)[0]
            self._item_offsets = offsets
        return self._item_offsets or []

    def item_offsets(self) -> list[int]:
        """
        Method for webapp (to refactor or remove later).
        Absolute offsets of the miph records in an mlph section.
        """
        base = self.offset + self.header_len
        return [base + rel for rel in self._record_offsets()]

    def verify(self, envelope: "ITLHeader | None" = None,
               body_len: int | None = None) -> None:
        """
        Проверить фрейм секции и триггернуть проверку для дочернего блока.

        Сериализованный размер должен совпадать с total_len.
        Для mfdh-ребёнка нужны общий заголовок библиотеки и
        длина тела для перекрёстных проверок; mhgh, mlah, mlih и Raw
        проверяются без контекста.

        :raises: ValueError
        """
        if len(self.raw) != self.header_len:
            raise ValueError(
                f"msdh {self.kind!r} at 0x{self.offset:X}: raw header "
                f"{len(self.raw)} bytes != header_len {self.header_len}"
            )
        if len(self.inner_sections) != 1:
            raise ValueError(
                f"msdh {self.kind!r} at 0x{self.offset:X}: expected exactly "
                f"one inner section, got {len(self.inner_sections)}"
            )
        child = self.inner_sections[0]
        payload_len = len(child.dump)
        if len(self.raw) + payload_len != self.total_len:
            raise ValueError(
                f"msdh {self.kind!r} at 0x{self.offset:X}: serialized size "
                f"{len(self.raw)} + {payload_len} != "
                f"total_len {self.total_len}"
            )
        if isinstance(child, MFDH):
            if envelope is None or body_len is None:
                raise ValueError(
                    f"msdh mfdh at 0x{self.offset:X}: envelope and body "
                    f"length are required to verify the mfdh block"
                )
            child.verify(envelope, body_len)
        else:
            child.verify()

    def __repr__(self):
        return (
            f"MSDH({self.kind!r}, subtype={self.subtype}, "
            f"offset=0x{self.offset:X}, header_len=0x{self.header_len:X}, "
            f"total_len=0x{self.total_len:X}, end=0x{self.end:X}, "
            f"payload_len=0x{self.total_len - self.header_len:X})"
        )
