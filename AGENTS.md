# AGENTS.md

## What this is

Home of the python part of the iTunes-library project: the `.itl` parser
(`app/`), the read-only web UI ITL Explorer (`main.py`), the CLI tools
(`tools/`) and the tests (`tests/`). The knowledge store is `docs/` (all
Russian, terminology block in `docs/TERMS.md` — add every new term there).

The same files still exist in `~/Documents/Projects/itl-player` — that repo
keeps the rust side (itl-core/itl-sync), the format research journal
(NOTES.md) and its own working copies. New python work happens here;
itl-player's copies are not the place to edit.

## The doc store

- `docs/FUNDAMENTALS.md` — the itl/itunes format bible (condensed; the full
  research journal stays in `itl-player/NOTES.md` — do not re-derive facts
  that are already VERIFIED there)
- `docs/PARSER.md` — parser structure, verify() contract, open TODOs
- `docs/WEBAPP.md` — ITL Explorer webapp
- `docs/TOOLS.md` — CLI tools (`itl_inspect.py`, `artwork_fix.py`,
  `ipod_inspect.py`)
- `docs/IPOD.md` + `docs/LIBGPOD.md` — iPod device formats and the libgpod
  reference build (test images and the live-device dump stay in itl-player)
- `docs/ARTWORK.md` — artwork gap repair

Facts marked VERIFIED were cross-checked on the real library (iTunes
12.13.10.3, Windows) or the iPod device; everything else is
observation/hypothesis. When you verify a fact, mark it VERIFIED and record
where.

## Commands

```bash
# requires Python 3 + `cryptography` (no venv, no lockfile)
python3 tools/itl_inspect.py "<copy of the library>/iTunes Library.itl" \
                             --xml "<copy of the library>/iTunes Library.xml" --limit 5

# web UI (FastAPI + static frontend, read-only; deps in .venv, manual: docs/WEBAPP.md)
make web                                   # live library, .venv python, http://127.0.0.1:8000
make web ITL="/path/to/iTunes Library.itl" PORT=8001
.venv/bin/python main.py --itl "/nvme2tb/iTunes/iTunes Library.itl" [--host 127.0.0.1] [--port 8000]

# tests (stdlib unittest; live checks read ITL_TEST_PATH)
make test                                  # defaults to tests/test_library.itl (gitignored)
make test ITL="/path/to/iTunes Library.itl"
ITL_TEST_PATH=tests/test_library.itl .venv/bin/python -m unittest tests.test_webapp -v

# artwork gap repair (manual in docs/ARTWORK.md — never writes the .itl)
python3 tools/artwork_fix.py enumerate "/nvme2tb/iTunes/iTunes Library.itl" --work-dir /tmp/artwork
python3 tools/artwork_fix.py verify --report /tmp/artwork/report.json
python3 tools/artwork_fix.py apply "/nvme2tb/iTunes/iTunes Library.itl" --report /tmp/artwork/report.json [--dry-run]
```

`--limit` defaults to 10; `--xml` enables the .itl-vs-XML cross-check. The
tools never modify the input `.itl`.

## Hard rules (from itl-player)

- The live library `/nvme2tb/iTunes/iTunes Library.itl` is iTunes-owned:
  never write to it; experiment only on copies.
- `.itl` is the only source of truth; `iTunes Library.xml` is an export
  iTunes never reads back.
- Track identity is the PID (`mith` @0x80); the numeric Track ID is not
  stable.
