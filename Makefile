VENV   := .venv
PYTHON := $(VENV)/bin/python
PIP    := $(VENV)/bin/pip

.PHONY: setup run ui clean reset-db help score-only

## setup  — create virtual environment and install all dependencies
setup:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip -q
	$(PIP) install -r requirements.txt
	@echo "\n✓ Setup complete. Run: make run"

## run    — start Ollama (if not running) and execute the pipeline. caffeinate prevents sleep on macOS while the script is running.
run:
	@caffeinate -i bash start.sh

## ui     — build the web UI (if needed) and start the local server at http://localhost:5057
## Starts Ollama automatically the first time you click "Tune from resume" or "Run pipeline".
ui:
	@test -f $(PYTHON) || (echo "ERROR: venv not found. Run 'make setup' first." && exit 1)
	@test -d ui/node_modules || (cd ui && npm install)
	@cd ui && npm run build
	@caffeinate -i $(PYTHON) ui_server.py

## clean  — remove generated output files (keep DB and venv)
clean:
	rm -f apply_list.md apply_list.csv
	@echo "✓ Output files removed."

## reset-db — clear the seen-jobs database so all URLs are re-evaluated
reset-db:
	rm -f seen_jobs.db
	@echo "✓ Seen-jobs database cleared."

## help   — show this message
help:
	@echo ""
	@echo "  make setup     Create venv + install dependencies"
	@echo "  make run       Start Ollama (if needed) and run the pipeline"
	@echo "  make ui        Build + serve the web UI at http://localhost:5057"
	@echo "  make clean     Remove apply_list.md and apply_list.csv"
	@echo "  make reset-db  Clear seen_jobs.db (re-process all URLs next run)"
	@echo ""

## score-only — skip scraping and run AI scoring on the cached data
score-only:
	@caffeinate -i $(PYTHON) main.py --score-only
