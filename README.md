# itunx

Python-часть проекта iTunes-библиотеки: парсер `iTunes Library.itl`,
read-only веб-интерфейс ITL Explorer, инструменты и исследования iPod.

## Состав

| Путь | Что это |
|---|---|
| `app/` | парсер `.itl`: конверт `hdfm`, AES-128-ECB + zlib, обход `msdh`-секций, записи `mith`/`mhoh`; карта проверенных полей в `app/__init__.py` |
| `main.py` | ITL Explorer: FastAPI-бэкенд + статический фронтенд (read-only) |
| `tools/` | `itl_inspect.py` (CLI + кросс-чек с XML), `artwork_fix.py` (вшивание обложек), `ipod_inspect.py` (iTunesDB/ArtworkDB), C-харнессы libgpod |
| `tests/` | stdlib-unittest; живые проверки гейтятся `ITL_TEST_PATH` |
| `docs/` | документация (рус.), блок терминов — `docs/TERMS.md` |

## Быстрый старт

```bash
python3 tools/itl_inspect.py "/nvme2tb/iTunes/iTunes Library.itl" \
                             --xml "/nvme2tb/iTunes/iTunes Library.xml" --limit 5

# web UI (read-only): зависимости (fastapi/uvicorn) в .venv
python3 -m venv .venv && .venv/bin/pip install fastapi uvicorn
make web                       # http://127.0.0.1:8000

make test                      # tests/test_library.itl (gitignored)
```

Требуется Python 3 + `cryptography`. 
## Документация

- [docs/FUNDAMENTALS.md](docs/FUNDAMENTALS.md) — формат `iTunes Library.itl`, iTunes, XML, обложки, маппинг путей — сжатая выжимка проверенных фактов
- [docs/PARSER.md](docs/PARSER.md) — python-парсер: слои, контракт verify, карты полей, открытые TODO
- [docs/WEBAPP.md](docs/WEBAPP.md) — веб интерфейс для просмотра содержимого itl
- [docs/TOOLS.md](docs/TOOLS.md) — CLI-инструменты - прослойка между вем интерфейсом и библиотекой
- [docs/IPOD.md](docs/IPOD.md) — iPod Video 5.5g: iTunesDB, ArtworkDB, ithmb, маппинг `.itl` ↔ устройство
- [docs/LIBGPOD.md](docs/LIBGPOD.md) — эталонная сборка libgpod 0.8.3
- [docs/ARTWORK.md](docs/ARTWORK.md) — починка обложек (`tools/artwork_fix.py`)
- [docs/TERMS.md](docs/TERMS.md) — блок терминологии

## Источники

## Лицензия

GPL-3.0+ (`LICENSE`).
