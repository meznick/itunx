import struct

from app.sections.base import BaseSection
from app.sections.mhoh import MHOH
from app.sections.miih import MIIH


class MIQH(MIIH):
    """Запись mlqh; неизвестные поля заголовка сохраняются как есть."""

    MAGIC = b"miqh"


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
                          declared_length=struct.unpack_from(">I", value, 4)[0])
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
