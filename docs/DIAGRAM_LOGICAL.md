# Диаграмма логической структуры `.itl`

Вид «изнутри наружу»: `msdh`-фрейм → дочерняя секция → записи и их
потомки. Физическая структура (файл → конверт → тело → фреймы) —
[DIAGRAM_PHYSICAL.md](DIAGRAM_PHYSICAL.md).

Источник: разбор `tests/test_library.itl` (iTunes 12.13.10.3) парсером
`app/parser.py`, 2026-12-17. В диаграмме только константы формата (magic,
`header_len` записей), без размеров и счётчиков конкретной библиотеки.
Все смещения записей — абсолютные в распакованном теле.

```mermaid
flowchart TB
    MSDH["msdh · 96 B header<br/>magic · header_len · total_len · subtype"]

    MSDH --> MFDH["mfdh · 144 B<br/>LE-зеркало ITLHeader"]
    MSDH --> MHGH["mhgh · header_len=0x118<br/>mhoh* · 24 B headers<br/>types 503 / 508 / 511 / 514 / 517"]
    MHGH --> MHOH_G["514 · XML plist<br/>per-track play state: bktm / hbpl / plct / tstm / version"]

    MSDH --> MLAH["mlah · list header<br/>item_count @+8"]
    MLAH --> MIAH["miah · hlen=88<br/>child_count @0xC · Album ID @0x10<br/>Album PID @0x14 · rating/flag @0x28/@0x29"]
    MIAH --> MHOH_A["mhoh* · 24 B headers<br/>300 альбом / 301 артист / 302 album artist"]

    MSDH --> MLIH["mlih · list header"]
    MLIH --> MIIH["miih · hlen=100"]
    MIIH --> MHOH_I["mhoh*"]

    MSDH --> MLTH["mlth · list header<br/>item_count @+8"]
    MLTH --> MITH["mith · hlen=756<br/>fixed track header"]
    MITH --> MHOH_T["mhoh* · 16 B headers<br/>string fields · types 2..60"]

    MSDH --> MLPH["mlph · list header"]
    MLPH --> MIPH["miph · hlen=3500<br/>mhoh и mtph"]
    MIPH --> MTPH["mtph* · 84 B<br/>член плейлиста"]
    MIPH --> MHOH_P["mhoh*"]

    MSDH --> MLQH["mlqh · header_len=112"]
    MLQH --> MHOH_700["mhoh · type 700<br/>play-filter plist"]
    MLQH --> MIQH["miqh* · hlen=0xE4"]
    MIQH --> MHOH_702["mhoh · types 702 / 703"]

    MSDH --> MLSH["mlsh · header_len=44"]
    MLSH --> MSPH["msph* · header_len=48"]
    MSPH --> MHOH_800["mhoh · type 800<br/>XML plist настроек"]

    MSDH --> MLRH["mlrh · header_len=92"]
    MLRH --> MPRH["mprh* · 24 B"]

    MSDH --> STSH["stsh · 96 B<br/>mhoh 900/901 при наличии"]
    STSH --> MHOH_ST["mhoh* · cloud state"]

    MSDH -->|сырой payload| RAWXML["raw_xml · subtype 19<br/>сырой XML plist"]
    MSDH -->|сырой payload| RAWFILE["raw_file · subtype 4<br/>сырой URI / путь"]

    classDef frame fill:#1e3a5f,color:#fff,stroke:#3b82f6
    classDef list fill:#263b32,color:#fff,stroke:#4ade80
    classDef record fill:#49351e,color:#fff,stroke:#d6a354
    classDef raw fill:#49351e,color:#fff,stroke:#d6a354

    class MSDH frame
    class MLAH,MLIH,MLTH,MLPH,MLQH,MLSH,MLRH list
    class MFDH,MHGH,MIAH,MIIH,MITH,MIPH,MTPH,MIQH,MSPH,MPRH,STSH record
    class MHOH_A,MHOH_I,MHOH_T,MHOH_P,MHOH_G,MHOH_700,MHOH_702,MHOH_800 record
    class RAWXML,RAWFILE raw
```

## Легенда

- **`msdh`** — фрейм секции: 96-B заголовок + payload; `header_len` дочерней
  секции лежит в payload @+4, `item_count` списков — @+8 (**это количество
  элементов, а не длина**).
- **`mfdh`** — ровно 144 B: little-endian зеркало `ITLHeader` (все
  дублированные поля сверяются в `MFDH.verify`). Встроенных plist'ов в
  самом `mfdh` нет — на живой библиотеке секция заканчивается на 144 B.
- **`mhgh`** — инфо о библиотеке; заголовок переменной длины (`header_len`,
  в живой библиотеке 0x118), далее `mhoh` с **24-байтными** заголовками
  (стандартный `mhoh` — 16 B). Типы записей: 503/517 — непрозрачные
  бинарные (517 — 16-байтовый блоб), 508 — имя библиотеки (гипотеза),
  511 — папка медиатеки (голая UTF-16LE строка, VERIFIED против XML
  `Music Folder`), **514 — встроенный XML plist с per-track play-state
  ключами `bktm`/`hbpl`/`plct`/`tstm`/`version`** (наблюдение 2026-12-17:
  на живой библиотеке этот plist лежит именно в `mhgh` 514, а не в
  `mfdh`; комментарий `app/parser.py:308` называет его mfdh-вложенным).
- **Списки** (`mlah`/`mlih`/`mlth`/`mlph`/`mlsh`/`mlrh`/`mlqh`) — payload
  начинается с собственного заголовка списка (`header_len` @+4, `item_count`
  @+8), затем записи, сцепленные по `total_len` @+8.
- **`miah`** (`mlah`, `hlen=88`): `child_count` @0xC (число mhoh-потомков),
  **Album ID** @0x10 (на него ссылается трек — `mith` @0xDC, см.
  FUNDAMENTALS §5), **Album PID** @0x14 (уникален, в теле больше нигде не
  встречается), флаг сборника @0x1D, рейтинг/флаг @0x28/@0x29
  (FUNDAMENTALS §8). Строки — свои `mhoh` с **24-байтовыми заголовками**:
  300 альбом, 301 артист, 302 album artist.
- **`miih`** (`mlih`, `hlen=100`) — записи артистов с дочерними `mhoh`; остальные поля заголовка не изучены.
- **`mith`** (`mlth`, `hlen=756`) — fixed-header скаляров (в т.ч. Album ID
  @0xDC) + цепочка `mhoh` с 16-байтными заголовками (типы 2..60; текстовые
  типы 2/3/4/5/8/11/12/13/14/27/30/31/32, остальные непрозрачны).
- **`miph`** (`mlph`, `hlen=3500`) — запись плейлиста: `mtph` (84 B на
  члена) и `mhoh` разбираются; неизвестные поля заголовков сохраняются.
- **`mlqh`** (`header_len=112`) — состояние `PlayQueueManager`, `mhoh` type 700 (plist с
  `play-filter-info`) + записи `miqh` (`hlen=0xE4`), каждая с парой
  `mhoh` 702/703 (UTF-16 текст).
- **`mlsh`** (`header_len=44`) — `msph` (`header_len=48`), внутри `mhoh`
  type 800 — XML plist настроек.
- **`mlrh`** (`header_len=92`) — записи активности плейлистов `mprh` по 24 B (статический анализ, `re-results.md`, Round 4).
- **`stsh`** — в тестовой медиатеке пустая секция; формат допускает mhoh 900/901 (статический анализ, `re-results.md`, Round 3).
- **`raw_xml` / `raw_file`** — `RAW_SUBTYPES`: payload без child-магии,
  дочерних записей нет.
