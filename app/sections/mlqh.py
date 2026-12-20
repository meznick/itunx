import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH
from app.sections.miih import MIIH


class MIQH(MIIH):
    """Запись истории очереди воспроизведения; отсутствующие в коротком заголовке поля равны None."""

    MAGIC = b"miqh"

    # (имя, смещение, формат); неизвестные значения не интерпретируются.
    FIELDS = (
        ("kind", 0x10, "B"), ("kind_high_bytes", 0x11, "3s"),
        ("unknown_14", 0x14, "I"),
        ("unknown_18", 0x18, "I"), ("handler_id", 0x1c, "Q"),
        ("track_pid", 0x24, "Q"), ("group2", 0x2c, "Q"),
        ("group3", 0x34, "Q"), ("group4", 0x3c, "Q"),
        ("time_low", 0x44, "I"), ("timestamp", 0x48, "I"),
        ("source_version", 0x4c, "I"), ("source_marker", 0x50, "4s"),
        ("source_namespace", 0x54, "4s"), ("flag_58", 0x58, "B"),
        ("flag_59", 0x59, "B"), ("flag_5a", 0x5a, "B"),
        ("flag_5b", 0x5b, "B"), ("id_a", 0x5c, "Q"),
        ("id_b", 0x64, "Q"), ("unknown_6c", 0x6c, "I"),
        ("unknown_70", 0x70, "B"), ("flag_71", 0x71, "B"),
        ("unknown_72", 0x72, "2s"), ("unknown_74", 0x74, "I"),
        ("match_position", 0x78, "I"),
        ("unknown_7c", 0x7c, "Q"), ("id_c", 0x84, "Q"),
        ("id_d", 0x8c, "Q"), ("padding", 0x94, "80s"),
    )

    def __init__(self, raw_data: bytes, offset: int = 0):
        super().__init__(raw_data, offset)
        for name, pos, fmt in self.FIELDS:
            value = (struct.unpack_from("<" + fmt, self.raw_header, pos)[0]
                     if pos + struct.calcsize(fmt) <= self.header_len else None)
            setattr(self, name, value)

    @property
    def time_field(self):
        """Всё 64-битное поле времени: младшая и старшая части на диске."""
        if self.time_low is None or self.timestamp is None:
            return None
        return self.time_low | (self.timestamp << 32)

    @property
    def source_descriptor(self):
        """64-битное поле версии и кода источника в порядке LE."""
        if self.source_version is None or self.source_marker is None:
            return None
        return self.source_version | (int.from_bytes(self.source_marker, "little") << 32)

    @property
    def queue_flags(self):
        """Пять байтов единого поля флагов в порядке структуры iTunes."""
        values = (self.flag_58, self.flag_59, self.flag_5a, self.flag_5b, self.flag_71)
        return bytes(values) if all(value is not None for value in values) else None

    @property
    def unknown_44(self):
        return self.time_low

    @property
    def unknown_4c(self):
        return self.source_version

    @property
    def query_text(self):
        return next((x.value for x in self.inner_sections if x.type == 702), None)

    @property
    def match_text(self):
        return next((x.value for x in self.inner_sections if x.type == 703), None)


class MLQH(BaseSection):
    """Список записей miqh и предваряющих их элементов mhoh."""

    MAGIC = b"mlqh"

    def __init__(self, raw_data: bytes):
        super().__init__()
        if len(raw_data) < 20 or raw_data[:4] != self.MAGIC:
            raise ValueError("invalid mlqh block")
        self.raw = bytes(raw_data)
        self.header_len, self.unknown_08, self.child_count, self.item_count = struct.unpack_from(
            "<IIII", self.raw, 4
        )
        if not 20 <= self.header_len <= len(self.raw):
            raise ValueError("mlqh header length out of bounds")
        self.unknown_14 = struct.unpack_from("<I", self.raw, 20)[0] if self.header_len >= 24 else None
        self.flag_18 = self.raw[0x18] if self.header_len > 0x18 else None
        self.flag_19 = self.raw[0x19] if self.header_len > 0x19 else None
        self.unknown_1a = self.raw[0x1a:0x1c] if self.header_len >= 0x1c else None
        self.kind = self.raw[28:32] if self.header_len >= 32 else None
        self.padding = self.raw[0x20:self.header_len] if self.header_len > 0x20 else b""
        self.inner_sections = []
        off = self.header_len
        while off + 16 <= len(self.raw):
            tag = self.raw[off:off + 4]
            if tag not in (MHOH.MAGIC, MIQH.MAGIC):
                break
            total = struct.unpack_from("<I", self.raw, off + 8)[0]
            if total < 16 or off + total > len(self.raw):
                raise ValueError(f"mlqh: invalid record length {total} at +0x{off:X}")
            cls = MHOH if tag == MHOH.MAGIC else MIQH
            self.inner_sections.append(cls(self.raw[off:off + total], off))
            off += total
        self.section_end = off

    def verify(self):
        if self.child_count != sum(isinstance(x, MHOH) for x in self.inner_sections):
            raise ValueError("mlqh child count mismatch")
        if self.item_count != sum(isinstance(x, MIQH) for x in self.inner_sections):
            raise ValueError("mlqh item count mismatch")
        if self.section_end != len(self.raw):
            raise ValueError("mlqh records do not cover payload")
        self.verify_inner()

    @property
    def dump(self):
        head = bytearray(self.raw[:self.header_len])
        struct.pack_into("<IIII", head, 4, self.header_len, self.unknown_08,
                         self.child_count, self.item_count)
        return bytes(head) + b"".join(x.dump for x in self.inner_sections)


def parse_slst(data: bytes, depth: int = 0) -> dict:
    """Структура SLst; значения неизвестных правил остаются в hex."""
    if depth > 16 or len(data) < 136 or data[:4] != b"SLst":
        raise ValueError("invalid SLst header or nesting")
    count = struct.unpack_from(">I", data, 8)[0]
    result = {"magic": "SLst", "version_hex": data[4:8].hex(),
              "rule_count": count, "match_operator": struct.unpack_from(">I", data, 12)[0],
              "header_hex": data[:136].hex(), "rules": []}
    offset = 136
    for _ in range(count):
        if offset + 56 > len(data):
            raise ValueError("truncated SLst rule")
        field, operator = struct.unpack_from(">II", data, offset)
        size = struct.unpack_from(">I", data, offset + 52)[0]
        end = offset + 56 + size
        if end > len(data):
            raise ValueError("SLst rule payload out of bounds")
        value = data[offset + 56:end]
        rule = {"field": f"0x{field:08X}", "operator": f"0x{operator:08X}",
                "header_hex": data[offset:offset + 56].hex(), "payload_hex": value.hex()}
        if field == 0 and value.startswith(b"SLst"):
            rule["nested"] = parse_slst(value, depth + 1)
        result["rules"].append(rule)
        offset = end
    if offset != len(data):
        result["trailing_hex"] = data[offset:].hex()
    return result


def parse_play_filter(data: bytes) -> dict:
    """Прочитать XML plist mhoh 700; распознанные бинарные блоки декодировать."""
    import plistlib

    def decode(value):
        if isinstance(value, dict):
            return {key: decode(item) for key, item in value.items()}
        if isinstance(value, list):
            return [decode(item) for item in value]
        if not isinstance(value, bytes):
            return value
        result = {"length": len(value), "hex": value.hex()}
        if len(value) >= 8 and value[:4] in (b"pqfs", b"pfeh"):
            result.update(magic=value[:4].decode("ascii"),
                          prefix=value[4:6].hex(),
                          declared_length=struct.unpack_from(">H", value, 6)[0])
            if value[:4] == b"pfeh" and len(value) >= 22:
                count = struct.unpack_from("<H", value, 20)[0]
                end = 22 + count * 2
                if end <= len(value):
                    result["text"] = value[22:end].decode("utf-16-le", "replace")
                    result["text_code_units"] = count
        elif value.startswith(b"SLst"):
            try:
                result["parsed"] = parse_slst(value)
            except ValueError as exc:
                result["parse_error"] = str(exc)
        return result

    return decode(plistlib.loads(data))
