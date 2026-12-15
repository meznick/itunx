# libgpod 0.8.3 — эталонная сборка для b007

Источник: `itl-player/docs/LIBGPOD.md` (копия, 2026-12-15). Код харнессов
(`tools/libgpod_check.c`, `tools/libgpod_offsets.c`) — в этом репозитории;
образы тест-стенда — `itl-player/ipod/`.

Цель: иметь закреплённую по версии сборку libgpod (референсная реализация
форматов iPod) с известным набором compile-time фич, чтобы сверять с ней
наши парсеры и проверять её read-only функции на копиях данных тестового
устройства.

Всё собирается в `/tmp/opencode/`, в репозиторий попадают только заметки и
харнессы.

## Пин версии

- Релиз: **libgpod 0.8.3** (последний апстримный, 2013; то, что шлёт Arch).
- Тарбол: `libgpod-0.8.3.tar.bz2` (sourceforge, проект gtkpod), sha256:
  `638a7959d04e95f1e62abad02bd33702e4e8dfef98485ac7d9d50395c37e955d`
- Патчи — рецепт Arch `libgpod 0.8.3-20`, коммит пакета
  `a74dc08b0f070f03ecc5b7ed12cd895ab0d64dee` («upgpkg: 0.8.3-20», 2026-01-13),
  repo `archlinux/packaging/packages/libgpod` на gitlab.archlinux.org
  (ветка `main`). Старый набор из 4 патчей (pkgrel 15) на современном gcc
  **не собирается** (incompatible-pointer-types стал ошибкой в gcc 14+).

Патчи (sha256, все применяются `-p1`):

```
02daa2b46d0cfdee14c9d96eabf903ba4638694e669c5cb0ec462076837ac2ff  libgpod-0.8.2-pkgconfig_overlinking.patch
9a5e649c79667b75a60adfe2d2a9e353c63d161e9a422e0d69c15bd124f9af63  libgpod-0.8.3-pkgconfig_sharp.patch
51aa60113936688631d2f9489b7dd97727eb6412f30aeeff0bee6398c9f6b3e9  libgpod-playcounts.patch
90112731daca580f12f96e9d62fe2174f0fb29dcfba5f5d2cb86eb4d4d7e88fa  libgpod-udev.patch
2fa96505e467632c24ffbfe02a5b4811c0ec162ea16ce1922ca78ac90ff7bd90  libgpod-0.8.3-libplist-2.2.patch
8e7099240387552d7a754962c51ca600a8210e2e3bbe6d0067afebfc40a1cba6  libgpod-0.8.3-libplist-2.3.patch
6bd0d2d20490c9130cb1b33097bef46ab0eb3c314ed4e18b8b4fdfa918e9af88  libgpod-0.8.3-implicit-int.patch
ea5a7ad6f12ba6d70de6be72f02337f21a0662ff4631e8c1a3afc1312804251e  libgpod-0.8.3-pointer-types.patch
```

Скачивание патчей (GitLab-API; веб у них за Anubis, API работает):

```bash
curl -sG "https://gitlab.archlinux.org/api/v4/projects/archlinux%2Fpackaging%2Fpackages%2Flibgpod/repository/files/<URL-encoded имя>/raw" \
     --data-urlencode "ref=main" -o <имя>
```

Тарбол: `https://downloads.sourceforge.net/sourceforge/gtkpod/libgpod-0.8.3.tar.bz2`
(прямой путь `/project/gtkpod/libgpod/0.8.3/...` на sf.net сейчас 404 —
качать по ссылке из PKGBUILD).

## Зависимости

Обязательные (на системе 2026-11 есть все): glib2 ≥2.8, sqlite3, libplist
≥2.2 (конфиг-чек чинится патчем `libplist-2.2`),
autoconf/automake/libtool/pkgconf, **intltool** (нужен autoreconf;
`pacman -S intltool`).

Опциональные в нашей сборке: gdk-pixbuf (артворк-декод, включён), libxml2
(SysInfoExtended, включён автоматически), libusb (есть). НЕ используются:
libimobiledevice (iPhone — выключен), hal (не установлен, авто-off),
pygobject (старые python-биндинги — off), taglib (есть в системе, конфиг
подхватит; на сборку не влияет).

gtk-doc/docbook-xsl — только для API-доков; у нас не ставились, сборка без
них проходит (docs не собираются, нам не нужны).

## Сборка

```bash
mkdir -p /tmp/opencode/libgpod-src && cd /tmp/opencode/libgpod-src
# скачать тарбол + 8 патчей, проверить sha256
tar xf libgpod-0.8.3.tar.bz2 && cd libgpod-0.8.3
for p in ../*.patch; do patch -p1 -i "$p"; done
autoreconf -fvi
CFLAGS="-O2 -Wno-incompatible-pointer-types -Wno-implicit-int" \
  ./configure \
    --prefix=/tmp/opencode/libgpod-install \
    --enable-udev --with-mono=no --with-python=no \
    --with-udev-dir=/tmp/opencode/libgpod-install/lib/udev \
    --without-libimobiledevice
make -j$(nproc) && make install
```

Замечания:

- `--with-udev-dir` уводим в префикс: с Arch-путём `/usr/lib/udev`
  `make install` падает на правах.
- udev/`--without-libimobiledevice` — наши дельты от Arch (он собирает с
  iPhone и ставит udev-callout в систему; классическому поду они не нужны).
- Итог: `libgpod.so.4.3.2`, `gpod-1.0/gpod/itdb.h`,
  `bin/ipod-read-sysinfo-extended`, `lib/udev/ipod-set-info` — всё в
  `/tmp/opencode/libgpod-install`.

## Проверка функций (read-only)

Харнесс: `tools/libgpod_check.c`. Компиляция (zsh не сплитит
`$(...)` — нужен `${=FLAGS}`):

```bash
export PKG_CONFIG_PATH=/tmp/opencode/libgpod-install/lib/pkgconfig
FLAGS="$(pkg-config --cflags --libs libgpod-1.0) $(pkg-config --cflags --libs gdk-pixbuf-2.0)"
gcc -o /tmp/opencode/libgpod-check/check tools/libgpod_check.c ${=FLAGS}
```

Данные — ТОЛЬКО копии, не живое устройство. Быстрый путь: смонтировать
образ `itl-player/ipod/test-device-30g.img` (ro) и разложить копии в
«фейковый под»:

```
fakepod/iPod_Control/{iTunes/iTunesDB, Artwork/ArtworkDB, Artwork/*.ithmb, Device/*}
```

Запуск:

```bash
LD_LIBRARY_PATH=/tmp/opencode/libgpod-install/lib ./check <не используется> fakepod out.png
```

Харнесс вызывает `itdb_parse()` (не `itdb_parse_file` — только parse()
линкует артворк из отдельного ArtworkDB, это задокументировано в их
FIXME), печатает mhbd-поля, плейлисты, покрытие статов, первые 3 трека,
декодит обложку.

ВАЖНО: если в `Device/SysInfo` пусто, артворк не парсится вообще — см.
ниже. Для проверки арта засейте копию SysInfo:
`printf 'ModelNumStr: MA446\n' > fakepod/iPod_Control/Device/SysInfo`.

`itdb_parse` при отсутствии каталога Artwork попытается его СОЗДАТЬ
(`g_mkdir` в `ipod_db_get_artwork_db_path`) — на ro-монте молча упадёт, на
rw — создаст. Не тыкать в живое устройство; у нас Artwork всегда есть.

## Результаты проверки (2026-11-08, пост-ресторный снапшот)

Всё сходится с нашими верифицированными цифрами:

- `itdb_parse`: version 0x73, tzoffset +10800, **3373 трека / 9
  плейлистов**, плейлисты с русскими именами и smart-флагами (`Последние
  добавленные`, `Самые популярные`, `Хай рейт` → `is_spl=yes`).
- `db->id` = `4c88c91a643b3f7a` — это **байт-реверс** нашего device GUID
  `7a3f3b641ac9884c` (libgpod читает поле как big-endian, мы — LE).
- mhit-поля == mith-полям .itl (3/3 точечно): rating 80, playcount 1/8/1,
  **soundcheck бит-в-бит** (1889/13244/6231 = mith@0x58), volume 0 (на
  устройстве 21 трек с volume≠0 — ровно как в .itl mith@0x40).
- Даты: mhit `time_played` = **unix-эпоха в локальном времени без TZ**;
  это ровно значение .itl (1904-эпоха) минус 2082844800, XML Play Date
  сходится 3/3.
- explicit: libgpod `explicit_flag` = u16 LE @0xA6 mhit; младший байт ==
  нашему байту content_rating (0x01/0x00 — 3/3). Кросс-валидация офсета
  0xA6.
- Артворк: с засеянным SysInfo — 3356 треков с обложками (совпадает с
  числом mhii в ArtworkDB), декод 100×100 и 200×200. Декодированная
  обложка **попиксельно идентична** нашему декодеру RGB565 LE (PSNR = ∞
  после фикса BMP-писателя).
- Модель: SysInfo пуст → `itdb_device_get_ipod_info` = Invalid, и из-за
  этого `itdb_device_supports_artwork` = FALSE → **артворк не парсится
  вообще**. `ModelNumStr: MA446` → модель A446 (VIDEO_BLACK), generation
  VIDEO_2 (5.5g), musicdirs 50, артворк живёт. Для Rufin это ровно путь
  «спросить модель у юзера и записать SysInfo».

## Найденные баги нашего инструментария (пофикшены тем же днём)

- `tools/ipod_inspect.py --art-id` адресовал **индекс списка**, а не
  image_id mhii (список начинается с image_id 100) — декодировал чужую
  обложку.
- `write_bmp` писал пиксели в порядке RGB, а BMP хранит BGR — каналы R/B
  были свапнуты во всех старых декодах (кросс-проверки не страдали:
  свапались оба размера одинаково).
