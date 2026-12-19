"""Shared contract for the .itl section and record classes."""

import abc


class BaseSection(abc.ABC):
    """Базовый класс заголовков (секций) .itl
    (msdh, mfdh, mhgh, mlah, miah, mith, mhoh).

    Подклассы разбирают свой байтовый диапазон в ``__init__`` и обязаны
    реализовать ``verify``. Разделение ответственности:

    - ``__init__`` держит структурные прекондишены, на которых стоит сам
      парсер (проверка magic, границы секции и тд) — битый
      файл падает сразу, с контекстом разбора, а не где-то позже.
    - ``verify`` проверяет только собственные поля, а
      вложенные секции лишь запускает (``verify_inner``), не перепроверяя
      их внутренности. Размер вложенных секций считается только у классов
      с собственным полем полной длины (total_len: msdh, mith, miah,
      mhoh) — там границы кадра заданы самим классом. Это пост-шаг
      разбора; подклассы могут принимать дополнительный контекст
      (заголовок itl header, длину тела).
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
        """Проверить собственные инварианты объекта; бросает ``ValueError``
        на первом нарушенном.

        Без побочных эффектов, вызывается в любой момент после
        конструирования — сразу после разбора, перед дампом или отдельно.
        Подклассы расширяют сигнатуру контекстом, который им нужен
        (например, ``ITLHeader`` для кросс-чека конверта), отсюда
        catch-all параметры.
        """
        ...

    def verify_inner(self, *args, **kwargs) -> None:
        """Запустить ``verify()`` всех вложенных секций с контекстом."""
        for sec in self.inner_sections:
            sec.verify(*args, **kwargs)
