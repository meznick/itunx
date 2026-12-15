# CLI-инструменты (`tools/`, itl-player)

Код живёт в `itl-player/tools/`. Источник: код инструментов и
`itl-player/NOTES.md` §20 (ipod_inspect).

## `tools/itl_inspect.py` — инспектор `.itl`

Тонкий CLI над парсером (`app.parser` + `app.sections`): сам форматирует
распарсенное для терминала, вся логика — в классах парсера.

```bash
python3 tools/itl_inspect.py "<копия библиотеки>/iTunes Library.itl" \
                             --xml "<копия библиотеки>/iTunes Library.xml" --limit 5
```

Требует Python 3 + `cryptography` (без venv). Вывод:

- `== header ==` — размер файла/шапки, версия iTunes, Library PID,
  crypt_size, сжатый/распакованный размер тела;
- `== sections ==` — таблица `msdh`-секций: смещение, длина, child-magic,
  header_len, item count;
- `== tracks ==` — первые `--limit` треков (id, play count, rating, skip,
  content rating, даты добавления/проигрывания, artist — name);
- `== cross-check ==` (с `--xml`) — golden-сверка play_count/rating/
  skip_count/play_date против XML (plistlib), дедуп по track_id (второй
  `mlth` дублирует купленное), расхождения id только в .itl / только в XML.

`--limit` по умолчанию 10. Файл не модифицируется никогда.

## `tools/artwork_fix.py` — починка обложек

Полное описание — ARTWORK.md. Кратко: `enumerate` (скан embedded-арта
мутагеном, кандидаты Deezer → manual → `.itc2`) → `verify` (пре-флайт,
exit 1 при проблемах) → `apply` (вшивание RGB → 600px LANCZOS → JPEG q90,
`APIC`/`covr`). `.itl` не пишется никогда.

## `tools/ipod_inspect.py` — инспектор iPod-баз

Работает по `--tree-root` (путь к `iPod_Control`; без монтирования — можно
на копию `tests/ipod-db/`) или по образу. Подкоманды: `mhbd` (шапка БД),
`census` (перепись mhsd-списков под mhbd, без полного разбора mhit),
`artdb` (структура ArtworkDB), `art` (декод обложки по mhii `image_id`,
`--out` — BMP). Исторические баги (пофикшены): `--art-id` адресовал индекс
списка, а не image_id (декодировал чужую обложку); `write_bmp` писал
пиксели RGB, BMP хранит BGR (каналы R/B свапались). Детали форматов —
IPOD.md.

## `tools/libgpod_check.c` / `tools/libgpod_offsets.c` — C-харнессы

Харнесс проверки эталонной сборки libgpod (itdb_parse, mhbd-поля,
плейлисты, статы, декод обложки) и проба раскладок структур против
установленных заголовков. Рецепт сборки и запуска — LIBGPOD.md.
