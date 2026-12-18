# structure: tools/

CLI-утилиты, целевое состояние - прослойка между парсером и итоговым клиентским приложением;
описание — `docs/TOOLS.md`.

## File map

- `itl_inspect.py` — инспектор `.itl` (конверт, секции, треки) + cross-check с XML.
- `artwork_fix.py` — ремонт обложек: enumerate → verify → apply; нужно `uv sync --extra artwork`.
- `ipod_inspect.py` — инспектор iPod: `mhbd`, `census`, `artdb`, `art` (iTunesDB/ArtworkDB/ithmb).
- `libgpod_check.c` / `libgpod_offsets.c` — C-харнессы эталонного libgpod; сборка — `docs/LIBGPOD.md`.

## Агентам

1. Здесь должна быть только CLI-обвязка — при реализации задач учитывать это.
