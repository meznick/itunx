"""Shared contract for the .itl section and record classes."""

import abc


class BaseSection(abc.ABC):
    """Base class for the .itl block classes (msdh, mfdh, mhgh, mith, mhoh).

    Subclasses parse their own byte range in ``__init__`` and must
    implement ``verify``. The split between the two:

    - ``__init__`` keeps the structural preconditions the parser itself
      depends on (magic check, header bounds, walking by total_len) —
      a corrupt file must fail there, with the parsing context, not
      somewhere random later.
    - ``verify`` covers the deferred invariants: serialized size versus
      the stored lengths, cross-checks against the envelope header,
      coverage of child elements. It is a post-parse stage and may take
      extra context (the envelope, the body length) per subclass.
    """

    def __init__(self):
        self._raw = None
        self._inner_sections = []

    @property
    def raw(self) -> bytes:
        """Сохранённые байты блока (как прочитаны из файла)."""
        return self._raw

    @raw.setter
    def raw(self, value: bytes) -> None:
        self._raw = value

    @property
    def inner_sections(self) -> list["BaseSection"]:
        return self._inner_sections

    @inner_sections.setter
    def inner_sections(self, value: list["BaseSection"]) -> None:
        self._inner_sections = value

    @property
    def dump(self) -> bytes:
        """Сериализовать блок: сохранённые байты + дампы дочерних секций.

        Классы с редактируемыми полями переопределяют свойство и патчат
        поля перед выдачей."""
        return self._raw + b"".join(
            sec.dump for sec in self.inner_sections
        )

    @abc.abstractmethod
    def verify(self, *args, **kwargs) -> None:
        """Check the object's invariants; raise ``ValueError`` on the
        first broken one.

        Side-effect-free and callable any time after construction — right
        after parsing, before dumping, or standalone to check integrity.
        Subclasses extend the signature with the context they need
        (e.g. the ``ITLHeader`` for envelope cross-checks), hence the
        catch-all parameters.
        """
        ...
