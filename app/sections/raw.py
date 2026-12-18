class Raw:
    def __init__(self, data: bytes):
        self._raw = data

    @property
    def raw(self) -> bytes:
        return self._raw

    @property
    def dump(self) -> bytes:
        return self._raw

    def verify(self) -> bool:
        """
        No verification available, this is raw data.
        """
        pass

    def __repr__(self):
        return f"Raw(len=0x{len(self._raw):X})"
