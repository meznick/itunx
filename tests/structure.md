# structure: tests/

## File map

- `test_parser.py` — тесты парсера (синтетические + живые под `ITL_TEST_PATH`)
- `test_explorer_frontend.cjs` — тесты JS-обработчиков дерева и инспектора
- `test_frontend.py` — обнаружение и запуск всех `test_*.cjs` из unittest; пропускается без Node.js при отдельном запуске
- `test_webapp.py` — тесты приложения (под `ITL_TEST_PATH` + fastapi/httpx)
- `test_library.itl` — копия живой библиотеки для тестов и исследования
- `ipod-db/` — дамп БД iPod для тестов и исследования

## Агентам

1. Новое поведение парсера — тест в `test_parser.py`.
2. Все тесты должны успешно выполняться.
3. Запуск — `make test` (использует `.venv/bin/python`, требует Node.js и тестовую медиатеку).
