# AGENTS.md

## What this is

Home of the python part of the iTunes-library project: the `.itl` parser
(`app/`), the read-only web UI ITL Explorer (`main.py`), the CLI tools
(`tools/`) and the tests (`tests/`). The knowledge store is `docs/` (all
Russian, terminology block in `docs/TERMS.md` — add every new term there).

## The doc store

- `docs/FUNDAMENTALS.md` — the itl/itunes format bible 
- `docs/PARSER.md` — parser structure, verify() contract
- `docs/DIAGRAM_PHYSICAL.md` + `docs/DIAGRAM_LOGICAL.md` — mermaid diagrams
  of the physical / logical `.itl` structure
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

## structure.md files

Each project part has a short `structure.md` (root, `app/`,
`app/sections/`, `tools/`, `tests/`, `docs/`) with a file map and agent
instructions. Use them to cut useless context: read the relevant
`structure.md` first instead of listing or reading the whole part. They
are maintained manually only (no generator) — update the matching file by
hand when files are added/removed or their purpose changes.

## Commands

```bash
# deps: pyproject.toml + uv.lock, managed by uv -> .venv (cryptography,
# fastapi, uvicorn; dev group httpx for TestClient; extra `artwork` =
# mutagen, pillow for tools/artwork_fix.py). System python3 only needs
# `cryptography` for the parser/CLI/tests.test_parser.
uv sync                                   # or: uv sync --extra artwork

# parser + CLI (system python3 OK if cryptography is installed; .venv otherwise)
python3 tools/itl_inspect.py "<copy of the library>/iTunes Library.itl" \
                             --xml "<copy of the library>/iTunes Library.xml" --limit 5

# web UI (FastAPI + static frontend, read-only; deps in .venv, manual: docs/WEBAPP.md)
make web                                   # live library, .venv python, http://127.0.0.1:8000
make web ITL="/path/to/iTunes Library.itl" PORT=8001
.venv/bin/python main.py --itl "/nvme2tb/iTunes/iTunes Library.itl" [--host 127.0.0.1] [--port 8000]

# tests (stdlib unittest; live checks + all of test_webapp gate on ITL_TEST_PATH)
# make test = 62 tests (47 parser incl. 12 live + 15 webapp), all pass with
# tests/test_library.itl present. Webapp tests SKIP silently (OK, skipped=N)
# if ITL_TEST_PATH is unset or fastapi isn't importable — check the skip count.
make test                                  # uses .venv/bin/python; ITL defaults to tests/test_library.itl (gitignored)
make test ITL="/path/to/iTunes Library.itl"
ITL_TEST_PATH=tests/test_library.itl .venv/bin/python -m unittest tests.test_webapp -v
ITL_TEST_PATH= .venv/bin/python -m unittest tests.test_parser  # synthetic only, live checks skipped

# artwork gap repair (manual in docs/ARTWORK.md — never writes the .itl)
python3 tools/artwork_fix.py enumerate "/nvme2tb/iTunes/iTunes Library.itl" --work-dir /tmp/artwork
python3 tools/artwork_fix.py verify --report /tmp/artwork/report.json
python3 tools/artwork_fix.py apply "/nvme2tb/iTunes/iTunes Library.itl" --report /tmp/artwork/report.json [--dry-run]
```

`--limit` defaults to 10; `--xml` enables the .itl-vs-XML cross-check. The
tools never modify the input `.itl`.

## Hard rules 

- `.itl` is the only source of truth; `iTunes Library.xml` is an export
  iTunes never reads back.
- Track identity is the PID (`mith` @0x80); the numeric Track ID is not
  stable.
