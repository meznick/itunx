# itunx

Репозиторий знаний для python-части проекта iTunes-библиотеки: инспектор
`.itl`, веб-интерфейс ITL Explorer, инструменты и исследования iPod.

Сейчас это только документация — код по-прежнему живёт в
`itl-player` (`app/`, `main.py`, `tools/`, `tests/`). Собранные здесь
заметки самодостаточны: фундаментальные сведения о формате
`iTunes Library.itl`, об iTunes и об iPod изложены в `docs/FUNDAMENTALS.md`
без необходимости открывать itl-player. При переносе кода ссылки на
пути в этих документах обновляются вместе с ним.

## Структура

| Файл | О чём |
|---|---|
| [docs/FUNDAMENTALS.md](docs/FUNDAMENTALS.md) | формат `iTunes Library.itl`, iTunes, XML, обложки, маппинг путей — сжатая выжимка проверенных фактов |
| [docs/PARSER.md](docs/PARSER.md) | python-парсер (`app/parser.py` + `app/sections/`): слои, контракт verify, карты полей, открытые TODO |
| [docs/WEBAPP.md](docs/WEBAPP.md) | ITL Explorer: read-only веб-интерфейс (FastAPI + статический фронтенд) |
| [docs/TOOLS.md](docs/TOOLS.md) | CLI-инструменты: `itl_inspect.py`, `artwork_fix.py`, `ipod_inspect.py` |
| [docs/IPOD.md](docs/IPOD.md) | iPod Video 5.5g: iTunesDB, ArtworkDB, ithmb, маппинг `.itl` ↔ устройство |
| [docs/LIBGPOD.md](docs/LIBGPOD.md) | эталонная сборка libgpod 0.8.3 (пин версии, патчи, проверка функций) |
| [docs/ARTWORK.md](docs/ARTWORK.md) | починка обложек библиотеки (`tools/artwork_fix.py`) |
| [docs/TERMS.md](docs/TERMS.md) | блок терминологии |

## Источники

Материал собран из `itl-player/NOTES.md` (исследование формата, ведётся с
2026-10), `itl-player/docs/` и кода `itl-player/app/`. В каждом файле указан
источник раздела; факты, помеченные VERIFIED, проверены на живой библиотеке
(iTunes 12.13.10.3, Windows) или на устройстве.

## Лицензия

GPL-3.0+ (`LICENSE`).
