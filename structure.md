# structure

- `app/` — основная логика парсера `.itl` — [app/structure.md](app/structure.md)
- `main.py` — запуск приложения на fastapi: поднимается бекенд и отдает фронт
- `tools/` — CLI-утилиты - прослойка между веб приложением и библиотекой — [tools/structure.md](tools/structure.md)
- `tests/` — юнит тесты проекта — [tests/structure.md](tests/structure.md)
- `docs/` — база знаний — [docs/structure.md](docs/structure.md)
- `Makefile`, `pyproject.toml`, `uv.lock` — запуск (`make test`, `make web`) и зависимости (uv)

Агентам: сначала открой `structure.md` нужной части; не читай чужие
части и `docs/` целиком; 

