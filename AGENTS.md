# AGENTS.md

## What this is

Knowledge repo for the python part of the iTunes-library project: the `.itl`
inspector (ITL Explorer webapp), the parser, tools, and the iPod research.
Docs-only for now — the code still lives in `~/Documents/Projects/itl-player`
(`app/`, `main.py`, `tools/`, `tests/`). When code moves here, update the
paths in the docs together with the move.

## The doc store

Living docs in `docs/`, all in Russian, with the terminology block in
`docs/TERMS.md` (add every new term there). Facts marked VERIFIED were
cross-checked on the real library (iTunes 12.13.10.3, Windows) or the
iPod device; everything else is observation/hypothesis. When you verify a
fact, mark it VERIFIED and record where.

Key files:

- `docs/FUNDAMENTALS.md` — the itl/itunes format bible (condensed; the full
  research journal stays in `itl-player/NOTES.md` — do not re-derive facts
  that are already VERIFIED there)
- `docs/PARSER.md` — python parser structure, verify() contract, open TODOs
- `docs/WEBAPP.md` — ITL Explorer webapp
- `docs/TOOLS.md` — CLI tools (`itl_inspect.py`, `artwork_fix.py`,
  `ipod_inspect.py`)
- `docs/IPOD.md` + `docs/LIBGPOD.md` — iPod device formats and the libgpod
  reference build
- `docs/ARTWORK.md` — artwork gap repair

## Hard rules (from itl-player)

- The live library `/nvme2tb/iTunes/iTunes Library.itl` is iTunes-owned:
  never write to it; experiment only on copies.
- `.itl` is the only source of truth; `iTunes Library.xml` is an export
  iTunes never reads back.
- Track identity is the PID (`mith` @0x80); the numeric Track ID is not
  stable.
