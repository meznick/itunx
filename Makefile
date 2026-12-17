# Python tooling for the ITL parser and the read-only web UI (itunx).
#
# `make test` runs the suite against the dev-library copy at
# tests/test_library.itl; override with `make test ITL=/path/to/file.itl`.
# The library copy is gitignored — real library data never goes into the repo.
#
# `make web` starts the app (main.py) on the project .venv at
# http://127.0.0.1:$(PORT), reading the live library by default; override
# with `make web ITL=/path/to/file.itl PORT=8000`.

# По умолчанию — интерпретатор проекта (.venv после `uv sync`): в нём есть
# и cryptography для парсера, и fastapi для тестов webapp.
PYTHON ?= .venv/bin/python
ITL ?= tests/test_library.itl

WEB_PYTHON ?= .venv/bin/python
WEB_ITL ?= /nvme2tb/iTunes/iTunes Library.itl
PORT ?= 8000

.PHONY: test web
test:
	@if [ ! -x "$(PYTHON)" ]; then \
		echo "missing $(PYTHON)"; \
		echo "create it: uv sync"; \
		exit 1; \
	fi
	@if [ ! -f "$(ITL)" ]; then \
		echo "missing test library: $(ITL)"; \
		echo "copy a dev .itl there, or run: make test ITL=/path/to/library.itl"; \
		exit 1; \
	fi
	ITL_TEST_PATH="$(ITL)" $(PYTHON) -m unittest discover -s tests -v

web:
	@if [ ! -x "$(WEB_PYTHON)" ]; then \
		echo "missing $(WEB_PYTHON)"; \
		echo "create it: uv sync (pyproject.toml + uv.lock)"; \
		exit 1; \
	fi
	$(WEB_PYTHON) main.py --itl "$(WEB_ITL)" --port $(PORT)
