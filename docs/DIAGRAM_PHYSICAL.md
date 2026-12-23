# Диаграмма физической структуры `.itl`

Вид «сверху вниз»: файл → конверт и тело на диске → распакованное тело →
`msdh`-фреймы. Логическая структура (фрейм → вложенные секции и записи) —
[DIAGRAM_LOGICAL.md](DIAGRAM_LOGICAL.md).

Источник: разбор `tests/test_library.itl` (iTunes 12.13.10.3) парсером
`app/parser.py`, 2026-12-17. Размеры и счётчики конкретной библиотеки в
диаграмму не вынесены — только константы формата, subtype'ы и порядок
секций (число фреймов задаёт `msdh_count`, обход — по `total_len`).

```mermaid
flowchart TB
    FILE["iTunes Library.itl"]

    FILE --> ENV["ITLHeader · 144 B · big-endian"]
    FILE --> ONDISK["Тело на диске<br/>zlib-поток; первые crypt_len B — AES-128-ECB"]

    ENV --> ENV_FIELDS["hdfm · header_len · lib_len<br/>версия формата · iTunes · msdh_count<br/>Library PID · счётчики<br/>crypt_len · TZ-оффсет · timestamp"]

    ONDISK --> PROCESS["AES-128-ECB decrypt префикса<br/>+ zlib decompress"]
    PROCESS --> BODY["ITL.body · распакованное тело<br/>little-endian"]

    BODY --> FRAMES["msdh-фреймы подряд<br/>обход по total_len"]

    FRAMES --> F0["msdh[0] · subtype=16<br/>mfdh · внутренний заголовок"]
    FRAMES --> F1["msdh[1] · subtype=12<br/>mhgh · информация о библиотеке"]
    FRAMES --> F2["msdh[2] · subtype=9<br/>mlah · альбомы (miah)"]
    FRAMES --> F3["msdh[3] · subtype=11<br/>mlih · артисты (miih)"]
    FRAMES --> F4["msdh[4] · subtype=1<br/>mlth · основной список треков (mith)"]
    FRAMES --> F5["msdh[5] · subtype=13<br/>mlth · купленные треки (mith)"]
    FRAMES --> F6["msdh[6] · subtype=20<br/>mlqh · play-filter записи (miqh)"]
    FRAMES --> F7["msdh[7] · subtype=23<br/>stsh · пустая секция"]
    FRAMES --> F8["msdh[8] · subtype=2<br/>mlph · плейлисты (miph)"]
    FRAMES --> F9["msdh[9] · subtype=14<br/>mlph · пустой список плейлистов"]
    FRAMES --> F10["msdh[10] · subtype=21<br/>mlsh · настройки библиотеки (msph)"]
    FRAMES --> F11["msdh[11] · subtype=19<br/>raw_xml · сырой XML plist"]
    FRAMES --> F12["msdh[12] · subtype=4<br/>raw_file · сырой URI / путь"]
    FRAMES --> F13["msdh[13] · subtype=15<br/>mlrh · записи mprh"]

    classDef envelope fill:#334155,color:#fff,stroke:#64748b
    classDef body fill:#1e3a5f,color:#fff,stroke:#3b82f6
    classDef frame fill:#263b32,color:#fff,stroke:#4ade80
    classDef raw fill:#49351e,color:#fff,stroke:#d6a354

    class ENV,ENV_FIELDS envelope
    class BODY,ONDISK,PROCESS,FRAMES body
    class F0,F1,F2,F3,F4,F5,F6,F7,F8,F9,F10 frame
    class F11,F12 raw
    class F13 frame
```

## Легенда

- **Конверт `ITLHeader`** — 144 B, big-endian, magic `hdfm`; `hdfm` —
  обратное написание `mfdh`. Поля-константы и переменные поля — по
  FUNDAMENTALS §2.
- **Тело на диске** — сжатый zlib поток; первые `crypt_len` байт (кап
  `MAX_CRYPT_LEN` = 102 400, выровнен на 16) зашифрованы AES-128-ECB с
  фиксированным ключом. `ITL.body` — уже распакованное тело, little-endian.
- **`msdh`-фрейм** — 96-B заголовок (только 4 реальных поля: `magic`,
  `header_len`, `total_len`, `subtype`; байты 16..96 — нули) + payload.
  `MSDH.SUBTYPES` сопоставляет subtype с 4-буквенным именем дочерней
  секции.
- **`raw_xml` (subtype 19) и `raw_file` (subtype 4)** — `RAW_SUBTYPES`:
  payload без child-магии. В живой библиотеке `raw_xml` — пустой plist
  `<dict/>`, `raw_file` — URI папки медиатеки `file://localhost//…`.
- **`stsh`** — в тестовой медиатеке заголовок 96 B без дочерних элементов; формат допускает mhoh 900/901 (см. `re-results.md`, Round 3).
- Индексы `msdh[0]..msdh[13]` — порядок обхода в живой библиотеке
  iTunes 12.13; число фреймов равно `msdh_count` из конверта.
