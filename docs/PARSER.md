# Python-парсер `.itl` (`app/parser.py` + `app/sections/`)

Код живёт в этом репозитории (`app/`, `main.py`, `tools/`, `tests/`).
Источник: код `app/` и `tests/` (2026-12-15), TODO-скан парсера.

Диаграммы структуры `.itl` (mermaid): [DIAGRAM_PHYSICAL.md](DIAGRAM_PHYSICAL.md)
— файл → конверт → тело → `msdh`-фреймы; [DIAGRAM_LOGICAL.md](DIAGRAM_LOGICAL.md)
— `msdh` → вложенные секции и записи.

## 1. Слои

1. **`ITLHeader`** (`app/parser.py`) — 144-байтовый big-endian конверт.
   Известные поля парсятся в атрибуты и пишутся обратно `to_bytes()`;
   остальные байты сохраняются в `raw` байт-в-байт.
2. **`ITL`** (`app/parser.py`) — обёртка файла: `decrypt_body()` (AES-128-ECB
   префикс + zlib), `parse_msdh_sections()` (обход тела по `total_len`),
   `compress_body()`/`to_bytes()` на запись, `tracks()` — все `mith` из
   обоих `mlth` (основной + purchased).
3. **Секции** (`app/sections/`): `MSDH` — фрейм секции; по subtype парсит
   внутренние `MFDH` (16), `MHGH` (12) и `MLAH` (9). Остальные subtypes
   (mlih/mlth/mlph/mlqh/stsh/mlsh/mlrh, raw- и unknown-) держат payload
   в `Raw`-контейнере; списки (`mlth`) ходятся лениво
   (`item_offsets()`/`items`).
4. **Записи**: `MITH` (756-байтовый заголовок + цепочка `mhoh`), `MIAH`
   (альбом: заголовок 88 Б + `mhoh` 300/301/302 с 24-байтовыми заголовками)
   и `MHOH` (текстовые типы декодятся, непрозрачные — диапазонами).
   Смещения `MITH`/`MHOH` — **абсолютные в расшифрованном теле**;
   `MLAH`/`MIAH` (как `MFDH`/`MHGH`) адресуют payload секции msdh.

## 2. Карты полей (`app/__init__.py`)

- `MITH_FIELDS` — единая таблица проверенных полей заголовка `mith` (имя,
  смещение, struct-формат, ширина, тип, заметка). Смещения VERIFIED против
  XML (Sound Check 0x58 — против тега `iTunNORM`, XML его не экспортирует);
  0x80 — 8 байт LE, он же Persistent ID; 0xA6 — байт, не u32.
- `MHOH_TYPES` — известные типы `mhoh`; `?` в имени = гипотеза без
  кросс-чека (6 sort_name?, 60 owner_name?, 508 library_name?); 300/301/302 —
  строки `miah` (альбом / артист / album artist). Полный каталог типов по
  владельцам (счётчики, раскладка) — FUNDAMENTALS.md §6.
- `TEXT_MHOH_TYPES` — только типы с раскладкой enc/slen/8 нулей (включая
  строки `miah` 300/301/302 и имя библиотеки `mhgh` 508); остальные
  (54, 56, 60) непрозрачны, длина там не счётчик символов.
- `HEADER_SIZE` = 144, `MAX_CRYPT_LEN` = 102400, `MAC_EPOCH_OFFSET` =
  2082844800; `UNKNOWN_STATIC_*` — верифицированные константы конверта.

## 3. Контракт verify()

Каждый класс наследует `BaseSection`: `__init__` ловит структурные
прекондишены (magic, границы, обход по total_len) — битый файл падает сразу
с контекстом; `verify()` проверяет **только собственные поля и кадр**
класса и запускает `verify()` вложенных секций (`verify_inner`), не
перепроверяя их внутренности. Размер вложенных секций считается только у
классов с собственным полем полной длины (`total_len`: msdh, mith, miah,
mhoh) — там границы кадра заданы самим классом. Каскад:

- `ITLHeader.verify()` — длина заголовка, константы 0x0C/0x3C/0x40/0x50/0x6C,
  нулевой гэп 0x68..0x6B, ASCII-перекодируемость версии.
- `MFDH.verify(envelope, body_len)` — кросс-чек всех дублированных полей
  (mfdh — LE-зеркало конверта) + `uncompressed_len` == длина тела + 144.
  Не верифицируются целиком 0x40/0x50 (сходится только первое u16-слово) —
  парсятся, но без проверки.
- `MSDH.verify()` — ровно одна внутренняя секция, сериализованный размер ==
  total_len (единственное место, где сверяется покрытие payload дочерней
  секцией: у mhgh/mlah нет своего total_len); каскад во внутреннюю секцию
  (MFDH — с контекстом конверта, MHGH/MLAH — без).
- `MLAH.verify()` / `MIAH.verify()` — у `mlah` число записей из заголовка
  (`item_count` @+8) равно пройденным `miah`; у `miah` (есть total_len)
  границы кадра, число потомков @0x0C равно пройденным `mhoh`, цепочка
  покрывает запись ровно до конца; каскад в `MIAH`/`MHOH`.
- `MHGH.verify()` — число записей @+8 (`child_count`) равно пройденным
  `mhoh`; каскад в `MHOH` (508 есть в `TEXT_MHOH_TYPES`, поэтому раскладку
  строки и переполнение длины проверяет сам `MHOH.verify`).
- `MITH.verify()` / `MHOH.verify()` — `mith` (есть total_len): границы
  кадра, поля заголовка помещаются в header_len, цепочка mhoh покрывает запись
  ровно до конца (не даёт элементу утечь в соседний трек); `mhoh` (есть
  total_len): кадр и текстовая длина не вылезает за элемент (декод при
  парсинге клампится, здесь флагуется).
- `ITL.verify()` — сначала `_inmemory_dump()` (сериализация секций с
  проставленными производными mfdh-полями), затем обход фреймов по байтам
  + семантический каскад. **После парсинга дамп обязан байт-в-байт
  совпасть с расшифрованным телом** — это гарантия сохранности байтов.

## 4. Запись

- `ITL.compress_body()`: дамп → verify → zlib; длина шифруемого префикса
  выводится из сжатого размера (`min(102400, len) & ~0xF`); при
  расхождении с записанной `crypt_len` сеттер проставляет её в конверт и
  mfdh (fan-out), тело пересобирается и пережимается, assert ловит
  нестабильный фикспойнт.
- Непрозрачный payload секции хранится в `Raw`-контейнере
  (`inner_sections[0].raw`); `MSDH.verify()` сверяет размер заголовка плюс
  `dump` дочерней секции с `total_len`. Распарсенные секции
  (mfdh/mhgh/mlah) правятся через атрибуты.

## 5. CLI и отладка

`tools/itl_inspect.py` — тонкая обёртка: `cmd_info` (конверт + таблица
секций), `cmd_tracks` (первые N треков), `cmd_verify` (кросс-чек с XML,
дедуп по track_id из-за второго mlth). Подробности — TOOLS.md.
`app/settings.py`: `DEBUG = True` дампит расшифрованное тело в
`/tmp/parsed_body` (ноутбук включает это на инспекции).

## 6. Тесты

`tests/test_parser.py` — юнит-тесты парсера; `tests/test_webapp.py` — тесты
веб-интерфейса. Живые проверки гейтятся `ITL_TEST_PATH` (путь к копии
`.itl`; для golden-сверки ещё `ITL_TEST_XML`), без него скипаются.
Тестовая копия — `tests/test_library.itl` (gitignored).

## 7. Открытые TODO парсера (скан 2026-12-15)

1. **Fan-out сеттеры** (parser.py:260): у `crypt_len` сеттер есть, у
   остальных дублированных полей (itunes_version, msdh_count, library_pid,
   track_count, playlist_count, album_count, artist_count,
   timezone_offset_sec, lib_update_timestamp, unknown_58) — нет; правка в
   одном заголовке рассинхронизирует пару. Счётчики/timestamp'ы при этом
   остаются verbatim (iTunes пересчитывает сам).
2. mfdh-вложенные per-track plist'ы (`bktm`/`hbpl`/`plct`/`tstm`/`version`) —
   открыто, должен ли писатель держать их в синке (parser.py:308).
   Наблюдение 2026-12-17: на живой библиотеке этот plist лежит в `mhgh`
   mhoh 514, а не в `mfdh` (см. [DIAGRAM_LOGICAL.md](DIAGRAM_LOGICAL.md)).
3. Неразобранные секции: mlih/miih, mlph/miph, mlqh, stsh,
   mlsh, mlrh; в webapp они честно помечены («Unexplored» / «miph layout
   not parsed yet»).
4. Гипотезы без кросс-чека: mhoh 6 (sort_name?), 60 (owner_name?); имя
   библиотеки mhgh-508; mfdh 0x40/0x50 за первым словом.
5. mhoh-типы 18/22/28/29/33/34/43/46/52/59 — есть в живой библиотеке,
   семантика не разобрана (каталог — FUNDAMENTALS.md §6); 56 —
   DownloadXmlBlock (XML plist).
6. msdh-факт «байты 16..96 нули во всех секциях» — наблюдение, не инвариант
   в verify().
7. `MITH.unknown` накапливает непрозрачные payload-диапазоны — в UI не
   показаны; в `main.py` диапазоны mfdh/msdh/конверта раскладываются на
   unknown-поля, у mith такого нет.

Закрыто 2026-12-17: диаграмма структуры `.itl` —
см. [DIAGRAM_PHYSICAL.md](DIAGRAM_PHYSICAL.md) и
[DIAGRAM_LOGICAL.md](DIAGRAM_LOGICAL.md); `structure.md` для каждой
части проекта с инструкциями для агентов — root, `app/`, `app/sections/`,
`tools/`, `tests/`, `docs/`.
