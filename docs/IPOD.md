# iPod Video 5.5g: устройство, iTunesDB, ArtworkDB, маппинг `.itl`

Источник: `itl-player/NOTES.md` §20 (спайки 2026-11-08 … 2026-12-13) и
`itl-player/docs/LIBGPOD.md`. Устройство: iPod Video 5.5g, 240 ГБ flashmod,
USB PID `05ac:1209`, серийник `000A2700162A97BB`. Все записи — только в
копии; устройство смонтировано read-only на время исследования.
Инструмент спайка — `tools/ipod_inspect.py` (этот репозиторий), раскладки
сверены с исходниками libgpod 0.8.3.

## 1. Геометрия и тест-стенд

- **2К-сектора** (2Kn): p1 94М «Empty» (firmware/diagnostic), p2 FAT32
  (16К-кластеры). LBA0 — гибридный сектор: загрузочный код FAT32 VBR
  («Pod ME») + таблица разделов по стандартным MBR-офсетам.
- Тест-стенд — образы в `itl-player/ipod/` (не копировались): `raw/front.img`
  (первые 100 МиБ `/dev/sdb`, после восстановления; `front-pre-restore.img` —
  до), sparse-образы `test-device.img` / `test-device-30g.img` (метка
  «IPOD USER», серийник 0x5cfc2807) через `losetup -P -b 2048`. Рецепт
  сборки образа — в NOTES §20.
- Живой дамп `itl-player/tests/ipod-db/` (695 МБ, зеркало
  `iPod_Control/{iTunes,Artwork,Device,Rufin}`, побайтовая сверка
  `MANIFEST.sha256`, в git не попадает); `ipod_inspect.py --tree-root
  <путь к ipod-db>` работает без монтирования.

## 2. SysInfo и модель

`iPod_Control/Device/SysInfo` — текстовые строки `Field: value`. На
восстановленном поде долго был **пуст** (0 байт даже после полного рестора
+ синка — штатное поведение iTunes 12.13 на этом флешмод-поде); в дампе
2026-12-13 появился (101 Б): `BoardHwName: iPod M68`, `pszSerialNumber:
9C7059DVV9M`, `ModelNumStr: MA446`, `FirewireGuid: 000A2700162A97BB` →
модель = 5.5g 30 ГБ по таблице libgpod (A444/A446/A664 = 30 ГБ,
A448/A450 = 80 ГБ). Пустой SysInfo → libgpod детектит модель INVALID →
артворк не парсится вовсе (не только детект). Путь «спросить модель у
юзера → записать SysInfo» проверен на копии: `ModelNumStr: MA446`
разблокировал модель A446 и артворк.

## 3. iTunesDB

- **mhbd** (244 Б): version=0x73 (эпоха iTunes 12.13), num_children=5 (после
  рестора; в живом дампе 2026-12-13 — version 0x30 и 8 списков), device
  GUID, platform=2 (Windows), lang="ru", tzoffset=10800 (UTC+3).
- **Библиотечный PID ходит по трём хранилищам с переворотом байтов**:
  mhbd@0x24 = `786a857cab5df54d`; те же байты дважды в frpd
  (`iTunesPrefs`, 0x0C и 0x60); в `.itl`-шапке = `4DF55DAB7C856A78` — те же
  16 hex-цифр в обратном порядке байтов (LE ↔ BE).
- Списки: mhsd — mhla (альбомы), mhlt (3373 трека), mhlp ×2 (9 плейлистов),
  mhlp. **mhit-заголовок = 624 байта** (раскладка iTunes 12; старые
  156-байтные из libgpod неактуальны).
- **Идентичность трека закрыта: host track PID = `mith` @0x80 = device
  dbid @0x70** (3373/3373) — iTunes сам пишет PID как dbid, отдельная
  таблица соответствий для синка не нужна. Плейлисты устройства host PID
  не несут — матчинг по паре (имя, kind). Мастер = device `is_mpl`
  (`iPod user`) / host-флаг `Master`.
- **dbid стабильны, но не гарантированно**: после пересборки БД почти все
  mhii song_id пережили (entry 101 совпал), но не все (entry 100 сменился)
  — маппить dbid↔mith при каждом синке, не кэшировать навсегда.
- Device GUID меняется при каждом ресторе (8fca9ea3… → 7a3f3b64… →
  d7b6c81c…); библиотечный PID и frpd — нет (та же библиотека).
- `iTunesControl` — резерв контрольной базы, **сплошные нули** (250 МБ →
  61,9 МБ между синками): штатное поведение iTunes 12.13 на
  video-поколении, контрольная база пересчитывается лениво. libgpod его
  не читает вообще.
- `iTunesPrefs.plist`: после рестора появился `EstimatedDeviceTotals`
  (totalDiskBytes/freeDiskBytes/totalMusicTracks/totalMusicSeconds,
  supportsAudio/Games/Photos/Videos) — готовый источник цифр ёмкости для
  карточки устройства.

## 4. Статы и даты на устройстве

- mhit-статы == mith-полям `.itl` бит-в-бит (3/3 точечно): rating,
  playcount, soundcheck (1889/13244/6231 = mith@0x58), volume.
- `time_played` = **unix-эпоха в локальном времени** (без TZ-нормализации)
  = значение `.itl` (1904-эпоха) − 2082844800. XML Play Date сходится 3/3.
- `explicit_flag` = u16 LE @0xA6 mhit, младший байт == content_rating `.itl`
  — независимое подтверждение офсета 0xA6 и для устройства.
- Сырые значения device == host у большинства неизменённых треков
  (rating 3009, playcount 3179, skipcount 2341, time_played 2663 из 3227
  пар); устройство может нести более новые on-device значения. Сравнивать
  и мержить в **сыром Apple-epoch пространстве**, конвертировать только на
  границе записи.
- Конвертация AAC 256 (флаг «Convert higher bitrate songs to AAC»):
  device size/bitrate/filetype законно отличаются от host (2536 lossless
  на поде как AAC) — файлы матчить только по идентичности.

## 5. ArtworkDB и ithmb

- **ArtworkDB** = `mhfd`(132) → `mhsd`(**u16** index, 96) → `mhli`(92) →
  `mhii`(152; image_id@0x10, song_id@0x14 = dbid, rating/даты/размер) с
  mhod-детьми. Вложенность: `mhii` → `mhod`(type 2 THUMBNAIL) →
  `mhni`(76; format_id@0x10, ithmb_offset@0x14, image_size@0x18) →
  **вложенный** `mhod`(type 3 FILE_NAME, строка `:F1028_1.ithmb` —
  ведущее `:` это Mac-разделитель пути, кодировка UTF-16).
- **Имена банков**: 1028 (100×100) → `F1028_1.ithmb`, 1029 (200×200) →
  `F1029_1.ithmb` / `F1029_2.ithmb`. Имя = `F<format_id>_<поколение>` —
  не версия прошивки, а поколение банка: банки **append-only**, при
  переполнении заводится следующий. Рестор переписывает компактно (ровно
  N×размер блока, офсеты с нуля, `_2` удаляется).
- **ithmb-файлы — сырые RGB565 LE без контейнеров** (IMBH/IMBW — это
  nano3g/classic+). Блоки фиксированного размера: 20000 Б (100×100×2) и
  80000 Б (200×200×2); для неквадратного арта ширина/высота/паддинги
  объявляют область контента внутри блока. Декод: stride=(w+hpad)×2,
  строк h, хвост блока игнорировать.
- **Верификация декода**: 80/80 записей — кросс-размерное сравнение
  (100×100 vs 200×200 после downscale) PSNR 27.2–45.4 дБ (медиана 35.9);
  декод libgpod (gdk-pixbuf) попиксельно равен нашему RGB565 LE (PSNR=∞).
- 3356 mhii распарсено (next_id=3469; после рестора 3456). Дельта записей
  (~17) остаётся открытой: фото-списки mhsd type 3 (FILE_LIST) не хожены.
- Имена банков в `mhni`-mhod: у файлов, записанных libgpod, — UTF-16LE
  (байт кодировки 2), у реального iTunes-файла — ASCII с ведущим `:`;
  парсер понимает 0/1/2 и срезает `:`.

## 6. Синк Rufin: метаданные и rebuild

Первый реальный синк форка оставил треки на поде без названий (2966/3384
только с mhod-путём). Причина: `update_track` передавал в libgpod
stats-only `TrackMetadata`, `replace_string` трактовал `None` как
«очистить», а скаляры были plain-значениями и безусловно обнулялись.
Исправление: весь `TrackMetadata` — Option-поля (`None` = не трогать) +
`merge_stats` эмитит metadata-ремонт для полей, где строка устройства
расходится с фактами `.itl`. Сверено с эталонным (iTunes-написанным) DB:
раскладка mhod-строк (16-байтовый расширенный заголовок, строка с +40) и
поля mhit-тела (artwork_count/artwork_size/has_artwork) совпадают
байт-в-байт. Режим **rebuild** — полная перегенерация БД устройства из
фактов `.itl` без переноса медиа (ArtworkDB и ithmb пересоздаются из
обложек хоста).

## 7. Smart-критерии: .itl ↔ iTunesDB

- Smart-критерии в `.itl` = те же `SLst`-блобы, что в iTunesDB: `mhoh` 0x65
  = device `mhod` type 51 (байт-в-байт для плоских плейлистов), 0x66 =
  Smart Info (112 Б; на устройстве другой, 72-байтный SPLPREF).
- Правила **вложенные**: rule с field 0x00 и значением, начинающимся с
  байт `SLst`, — групповой узел с вложенным ruleset (внутри групп — OR
  листьев media kind). Листья: 0x3C video kind (bitmask, AND/not), 0x10
  date added (in-the-last), 0x16 playcount (>, граница−1), 0x19 rating
  (>, iTunes пишет границу минус 1: «>3.5★» = 0x45), 0x85 — битовая маска
  статуса покупки/iCloud (бит 0 = скачано, гипотеза). При записи на
  устройство iTunes **расплющивает группы**: все device rules-блобы
  плоские (384 Б), OR(IS 1, IS 0x20) → binary-AND 0x21. libgpod 0.8.3
  вложенность не понимает — флаттенинг делать самим по образцу iTunes.
- «Загружено»-папки на устройство не синкаются; Genius-критериев в `.itl`
  нет.

## 8. libgpod 0.8.3 (b007)

Референсная реализация форматов iPod; закреплённая сборка с известными
фичами — полный рецепт в LIBGPOD.md. Ключевые факты:

- `itdb_parse` → 0x73, +10800, 3373/9 плейлистов (смарты распознаны,
  русские имена целы); mhit-статы == mith бит-в-бит; декод арта попиксельно
  равен нашему.
- `db->id` = байт-реверс device GUID (читает поле как BE, мы — LE).
- `itdb_device_get_ipod_info()` никогда не возвращает NULL: неизвестная
  модель = INVALID (0)/UNKNOWN (1). Гейт модели проверяет **значение**, а
  не указатель. `itdb_init_ipod` сам пишет SysInfo с `ModelNumStr`.
- `itdb_track_add()` присваивает уникальный случайный dbid сразу (не при
  записи).
- Своего version/ABI-символа у libgpod нет (153 экспорта, SONAME
  `libgpod.so.4`) — ABI-чек пакетным маркером `rufin-libgpod.abi`
  (`VERSION=0.8.3`, `LAYOUTS=sha256:<layouts.rs>`).
- **Ловушка**: `itdb_parse` при отсутствии каталога Artwork пытается его
  создать (g_mkdir) — никогда не давать ей rw-монт живого устройства;
  `itdb_parse_file` артворк не линкует вообще (их FIXME).
- Раскладки структур сняты C-пробой `tools/libgpod_offsets.c`: `Itdb_Track`
  640 Б (title 8, id 216, rating 292, time_played 280, explicit_flag 386,
  artwork 520, mhii_link 528), `Itdb_iTunesDB` 104 Б, `Itdb_Playlist` 224 Б,
  `Itdb_IpodInfo` 56 Б, `GList` 24 Б, `GError` 16 Б.

## 9. Открытые вопросы

- Раскладка mhit (624 Б): dbid, строка пути (mhod type 2), порядок mhods —
  вход для обратного переноса статистики и маппинга dbid↔mith. Через
  libgpod уже известно: time_played, explicit_flag @0xA6, soundcheck/
  rating/playcount/volume.
- `Play Counts` (mhdp) — для переноса otg-проигрываний.
- mhsd type 3 (FILE_LIST) в ArtworkDB — дельта записей 3356/3469.
- Порядок dbid в `mhgh` `.itl` (иголка dbid найдена не по 8-байтовой
  сетке).
- Версия прошивки (предполагается 1.2.x; загрузчик печатает «IPOD
  version: 0x%08x»); под ботинком — Rockbox-загрузчик (Apple-совместимый
  заголовок оставлен).
