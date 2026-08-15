# Job Discovery Pipeline
**This has only been used/tested on mac**

Local job-search pipeline that:
1. Queries official APIs and RSS feeds first, then uses JobSpy for LinkedIn, Indeed, and Google Jobs.
2. Hard-filters on location and experience before spending local LLM time.
3. Scores the remaining roles against `resume.txt` with Ollama.
4. Writes ranked markdown and CSV outputs plus a SQLite seen-URL cache.

---

## Current Search Bias
  **instructions to tune this to your specs this are in quick start**

- Remote roles must be explicitly U.S.-restricted.
- In-person and hybrid roles are limited to Portland, OR and Seattle, WA.
- Target role families include software engineering, implementation, integration, deployment, solutions, technical support, technical consulting, and field/application engineering.
- Roles that clearly require 5+ years are dropped before LLM scoring; explicit 4-year minimums are kept but scored more conservatively.
- Startup/small-team, client-facing, cross-functional, healthcare/public-safety, and contract-friendly roles are boosted.

---

## Prerequisites
 * this has only been tested on mac
 
| Requirement                  | Version |
| ---------------------------- | ------- |
| Python                       | 3.10+   |
| [Ollama](https://ollama.com) | latest  |
| `make`                       | any     |

---

## Quick Start

```bash
# 1. Install Ollama  (macOS - pick one)
brew install ollama
# or
curl -fsSL https://ollama.com/install.sh | sh

# 2. Pull a model  (you manage this yourself)
ollama pull llama3.1
# ollama pull mistral
# ollama pull phi3

# 3. Add your resume
Paste your plain-text resume into resume.txt excluding contact information.

# 4. Install dependencies
make setup

# 5. Tune constants.py 
- references to ollama model used and all variables for qualifications and the prompt.
- You can probably paste it into Claude or Chat along with your resume to update it all for you. 

# 7. Run
make run
```

`make run` starts Ollama if it is not already running, then launches the pipeline.

---

## Web UI

Instead of editing `constants.py`/`resume.txt` by hand and running `make run`, you can use the
local web UI to paste your resume, tune your search from it, and run the pipeline — all from the
browser.

```bash
make setup   # if you haven't already
make ui
```

Then open **http://localhost:5057**. Requires `node`/`npm` (for the one-time frontend build) in
addition to the Python prerequisites above. Clicking "Tune from resume" or "Run pipeline" starts
Ollama automatically if it isn't already running — no need to run `ollama serve` yourself.

If "Tune from resume" or "Run pipeline" fails with a browser-level error like **"Failed to
fetch"**, the backend server (`make ui`) isn't actually running/reachable — start (or restart) it
and reload the page.

---

## All Make Targets

| Command         | What it does                                                      |
| --------------- | ----------------------------------------------------------------- |
| `make setup`    | Create `.venv` and install all Python dependencies                |
| `make run`      | Start Ollama (if needed) and run the pipeline                     |
| `make ui`       | Build + serve the web UI at http://localhost:5057                 |
| `make clean`    | Remove `apply_list.md` and `apply_list.csv`                       |
| `make reset-db` | Clear `seen_jobs.db` so all URLs are re-evaluated on the next run |
| `make help`     | Show the target list in the terminal                              |

---

## Usage

```bash
source .venv/bin/activate
python job_pipeline.py
# or
make run
```

The pipeline:
1. Pulls RemoteOK, Remotive, Himalayas, and We Work Remotely RSS feeds first.
2. Runs JobSpy against LinkedIn, Indeed, and Google Jobs for the target metros.
3. Normalizes and deduplicates listings by URL.
4. Prefilters by seen URLs, seniority, target role family, strict U.S./metro location rules, description availability, and experience ceiling.
5. Ranks survivors with rule-based relevance signals before LLM scoring.
6. Scores the best candidates with Ollama, then adjusts for startup/client-facing/domain/experience fit.
7. Writes `apply_list.md`, `apply_list.csv`, and updates `seen_jobs.db`.

---

## Output Files

| File             | Description                                                                                                  |
| ---------------- | ------------------------------------------------------------------------------------------------------------ |
| `apply_list.md`  | Markdown list of qualifying jobs with title, company, location, employment type, fit signals, and LLM reason |
| `apply_list.csv` | CSV export including final score, raw LLM score, source, location, employment type, fit signals, and reason  |
| `seen_jobs.db`   | SQLite DB tracking evaluated URLs so future runs do not rescore the same links                               |

---

## Sources

| Source           | Method             | Notes                                                        |
| ---------------- | ------------------ | ------------------------------------------------------------ |
| LinkedIn         | JobSpy             | Queried via city-based searches                              |
| Indeed           | JobSpy             | Queried via city-based searches                              |
| Google Jobs      | JobSpy             | Queried via city-based searches                              |
| RemoteOK         | Public JSON API    | Remote board; filtered locally for explicit U.S. eligibility |
| Remotive         | Public JSON API    | Single full-feed request per run                             |
| Himalayas        | Public JSON API    | Strong structured location restrictions                      |
| We Work Remotely | Official RSS feeds | Uses category feeds instead of HTML scraping                 |

---

## Troubleshooting

**`ollama` not found**
Make sure Ollama is in your PATH. `make run` calls `start.sh`, which checks this first.

**Empty `apply_list.md`**
Lower `MIN_MATCH_SCORE`, widen `SEARCH_TERMS`, relax the experience regexes, or broaden `JOBSPY_LOCATIONS`.

**Model responses fail validation**
Switch to a larger or more instruction-following model such as `llama3`.

**A source keeps timing out**
Increase `SCRAPER_TIMEOUT_SECS` or temporarily remove that scraper from `run_scrapers_parallel()`.

---

## Architecture

```text
main()
├── run_scrapers_parallel()     official APIs / RSS first, then JobSpy
│   ├── scrape_remoteok()
│   ├── scrape_weworkremotely() RSS feeds
│   ├── scrape_remotive()
│   ├── scrape_himalayas()
│   └── scrape_jobspy()         LinkedIn, Indeed, Google Jobs
├── merge_and_normalize()       normalize fields and dedupe by URL
├── prefilter()                 seen URLs, seniority, role family, location, experience
├── rank_for_scoring()          heuristic ordering before Ollama
├── evaluate_batch()            Ollama scoring plus local fit adjustments
├── write_outputs()             apply_list.md + apply_list.csv
└── update_seen()               SQLite deduplication
```


allow it to run in the background while your screen is off

pgrep -f "make run"

caffeinate -w 23589 &
