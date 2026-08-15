from __future__ import annotations

import csv
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from flask import Flask, g, jsonify, request, send_from_directory

import config_runtime

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "ui" / "dist"
CLIENTS_DIR = ROOT / "data" / "clients"

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")

COOKIE_NAME = "jsid"
_JSID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

OLLAMA_API_TAGS = "http://127.0.0.1:11434/api/tags"


def _ollama_reachable() -> bool:
    try:
        return requests.get(OLLAMA_API_TAGS, timeout=1.5).ok
    except requests.RequestException:
        return False


def ensure_ollama_running() -> bool:
    """Starts `ollama serve` in the background if it isn't already up.

    Mirrors start.sh's check/start logic so the UI works without requiring
    the user to have already run `ollama serve` themselves.
    """
    if _ollama_reachable():
        return True
    try:
        subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        return False
    for _ in range(20):
        time.sleep(0.5)
        if _ollama_reachable():
            return True
    return False

# Scraping + local LLM scoring both take real time and share on-disk scratch
# files (scraped_jobs_cache.json, seen_jobs.db) per client; only ever run one
# pipeline subprocess at a time server-wide rather than trying to make the
# scrape/score path safe under concurrent runs.
_run_lock = threading.Lock()


@app.before_request
def _ensure_client_id() -> None:
    jsid = request.cookies.get(COOKIE_NAME)
    if not jsid or not _JSID_RE.match(jsid):
        jsid = secrets.token_urlsafe(24)
        g.new_jsid = jsid
    else:
        g.new_jsid = None
    g.jsid = jsid


@app.after_request
def _set_client_cookie(response):
    new_jsid = getattr(g, "new_jsid", None)
    if new_jsid:
        response.set_cookie(
            COOKIE_NAME,
            new_jsid,
            httponly=True,
            samesite="Lax",
            secure=request.is_secure,
            max_age=60 * 60 * 24 * 365,
        )
    return response


def _client_dir() -> Path:
    client_dir = CLIENTS_DIR / g.jsid
    client_dir.mkdir(parents=True, exist_ok=True)
    return client_dir


def _read_csv_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


_VALID_JOB_STATUSES = {"new", "applied", "dismissed"}


def _status_db_path(client_dir: Path) -> Path:
    return Path(config_runtime.load_config(client_dir)["DB_PATH"])


def _status_conn(client_dir: Path) -> sqlite3.Connection:
    """Opens the per-client seen_jobs.db and ensures job_status /
    tailored_resume exist.

    Kept independent of jobs_core.init_db(), which reads the mutable
    constants.DB_PATH global -- fine for the single-subprocess pipeline run,
    but unsafe here since this Flask process serves every client's requests
    concurrently and must never let one request's DB path leak into another's.
    """
    path = _status_db_path(client_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS job_status ("
        "url TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tailored_resume ("
        "url TEXT PRIMARY KEY, resume_text TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.commit()
    return conn


@app.post("/api/jobs/status")
def set_job_status_route():
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url") or "").strip()
    status = str(payload.get("status") or "").strip().lower()
    if not url or status not in _VALID_JOB_STATUSES:
        return (
            jsonify({"ok": False, "error": "A job url and a valid status are required."}),
            400,
        )

    conn = _status_conn(_client_dir())
    try:
        conn.execute(
            "INSERT INTO job_status (url, status, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(url) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at",
            (url, status, datetime.utcnow().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True, "url": url, "status": status})


@app.post("/api/jobs/tailored_resume")
def set_tailored_resume_route():
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url") or "").strip()
    resume_text = payload.get("resumeText")
    if not url or not str(resume_text or "").strip():
        return (
            jsonify({"ok": False, "error": "A job url and resume text are required."}),
            400,
        )

    conn = _status_conn(_client_dir())
    try:
        conn.execute(
            "INSERT INTO tailored_resume (url, resume_text, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(url) DO UPDATE SET resume_text=excluded.resume_text, updated_at=excluded.updated_at",
            (url, resume_text, datetime.utcnow().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True, "url": url})


@app.get("/api/health")
def health():
    return jsonify({"ok": True})


@app.get("/api/countries")
def countries_route():
    from jobspy.model import Country

    options = []
    for country in Country:
        if country.name in ("US_CANADA", "WORLDWIDE"):
            continue  # internal/pseudo entries, not real selectable countries
        names = [n.strip() for n in country.value[0].split(",") if n.strip()]
        value = names[0]
        label = max(names, key=len).title()
        options.append({"value": value, "label": label})
    options.sort(key=lambda o: o["label"])
    return jsonify({"countries": options})


@app.get("/api/defaults")
def get_defaults():
    return jsonify(
        {
            "config": config_runtime.get_default_config(_client_dir()),
            "resumeText": "",
        }
    )


def _ensure_llm_backend_ready(config: dict[str, Any]) -> tuple[bool, Any]:
    """Starts Ollama, or validates the Claude / OpenAI-compatible settings,
    per config.LLM_PROVIDER.

    Returns (ok, error_response_or_None).
    """
    provider = config.get("LLM_PROVIDER") or ("claude" if config.get("USE_CLAUDE") else "ollama")

    if provider == "claude":
        if not str(config.get("CLAUDE_API_KEY") or "").strip():
            return False, (
                jsonify(
                    {
                        "ok": False,
                        "error": "Enter your Claude API key first (AI model section).",
                    }
                ),
                400,
            )
        return True, None

    if provider == "gemini":
        if not str(config.get("GEMINI_API_KEY") or "").strip():
            return False, (
                jsonify(
                    {
                        "ok": False,
                        "error": "Enter your Gemini API key first (AI model section), or add GEMINI_API_KEY to a .env file.",
                    }
                ),
                400,
            )
        return True, None

    if provider == "openai_compatible":
        if not str(config.get("OPENAI_COMPAT_BASE_URL") or "").strip():
            return False, (
                jsonify(
                    {
                        "ok": False,
                        "error": "Enter the OpenAI-compatible base URL first (AI model section).",
                    }
                ),
                400,
            )
        if not str(config.get("OPENAI_COMPAT_MODEL") or "").strip():
            return False, (
                jsonify(
                    {
                        "ok": False,
                        "error": "Enter a model name for the OpenAI-compatible endpoint (AI model section).",
                    }
                ),
                400,
            )
        return True, None

    if not ensure_ollama_running():
        return False, (
            jsonify(
                {
                    "ok": False,
                    "error": "Couldn't start Ollama. Make sure it's installed (https://ollama.com/download) and try again.",
                }
            ),
            503,
        )
    return True, None


@app.post("/api/tune")
def tune_route():
    payload = request.get_json(silent=True) or {}
    resume_text = payload.get("resumeText", "")
    config = payload.get("config") or config_runtime.get_default_config(_client_dir())
    model = payload.get("model")

    ready, error_response = _ensure_llm_backend_ready(config)
    if not ready:
        return error_response

    try:
        updated = config_runtime.tune_config_from_resume(resume_text, config, model=model)
        return jsonify({"ok": True, "config": updated})
    except Exception as exc:  # pragma: no cover - defensive
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/api/resume/questions")
def resume_questions_route():
    payload = request.get_json(silent=True) or {}
    resume_text = payload.get("resumeText", "")
    job = payload.get("job") or {}
    config = payload.get("config") or config_runtime.get_default_config(_client_dir())
    model = payload.get("model")

    if not str(resume_text).strip() or not str(job.get("title") or "").strip():
        return jsonify({"ok": True, "questions": []})

    ready, error_response = _ensure_llm_backend_ready(config)
    if not ready:
        return error_response

    try:
        questions = config_runtime.generate_clarifying_questions(
            resume_text, job, config, model=model
        )
        return jsonify({"ok": True, "questions": questions})
    except Exception:
        # Non-critical: the Apply flow works fine without clarifying
        # questions, so a flaky/unavailable model here shouldn't block it.
        return jsonify({"ok": True, "questions": []})


@app.post("/api/resume/customize")
def customize_resume_route():
    payload = request.get_json(silent=True) or {}
    resume_text = payload.get("resumeText", "")
    job = payload.get("job") or {}
    config = payload.get("config") or config_runtime.get_default_config(_client_dir())
    model = payload.get("model")
    qa = payload.get("qa") or []

    if not str(resume_text).strip():
        return jsonify({"ok": False, "error": "Paste your resume before applying."}), 400
    if not str(job.get("title") or "").strip():
        return jsonify({"ok": False, "error": "Missing job details for this posting."}), 400

    ready, error_response = _ensure_llm_backend_ready(config)
    if not ready:
        return error_response

    try:
        tailored = config_runtime.customize_resume_for_job(
            resume_text, job, config, model=model, qa=qa
        )
        return jsonify({"ok": True, "resumeText": tailored})
    except Exception as exc:  # pragma: no cover - defensive
        return jsonify({"ok": False, "error": str(exc)}), 500


# Guards _current_proc/_current_proc_client_dir, read by /api/cancel from a
# different request thread than the one running _run_pipeline_in_background.
_current_proc_lock = threading.Lock()
_current_proc: subprocess.Popen | None = None
_current_proc_client_dir: Path | None = None


def _pipeline_command() -> list[str]:
    """Prefixes the pipeline command with caffeinate on macOS so a run started
    from the "Run pipeline" button keeps the machine awake for its duration,
    the same way `make run` does for the CLI path -- regardless of whether
    ui_server.py itself is running under caffeinate.
    """
    base = [sys.executable, "main.py"]
    caffeinate = shutil.which("caffeinate")
    if caffeinate:
        return [caffeinate, "-i", *base]
    return base


def _run_pipeline_in_background(client_dir: Path, env: dict[str, str]) -> None:
    global _current_proc, _current_proc_client_dir
    try:
        proc = subprocess.Popen(
            _pipeline_command(),
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        with _current_proc_lock:
            _current_proc = proc
            _current_proc_client_dir = client_dir
        _, stderr = proc.communicate()
        with _current_proc_lock:
            _current_proc = None
            _current_proc_client_dir = None

        if proc.returncode != 0:
            # main.py already writes stage="error"/"cancelled" to progress.json
            # on any exception it catches or on a clean cancel -- this is only
            # a fallback for a crash before that point (e.g. an import error),
            # or for a forceful kill after /api/cancel's terminate() didn't
            # exit the process in time.
            progress = config_runtime.read_progress(client_dir)
            if progress.get("stage") not in ("error", "cancelled"):
                tail = (stderr or "").strip()[-2000:]
                config_runtime.write_progress(
                    client_dir,
                    stage="error",
                    message=f"Pipeline failed with exit code {proc.returncode}",
                    error=tail or f"exit code {proc.returncode}",
                )
    except Exception as exc:  # pragma: no cover - defensive
        with _current_proc_lock:
            _current_proc = None
            _current_proc_client_dir = None
        config_runtime.write_progress(
            client_dir, stage="error", message=str(exc), error=str(exc)
        )
    finally:
        _run_lock.release()


@app.post("/api/cancel")
def cancel_route():
    with _current_proc_lock:
        proc = _current_proc
        running_client_dir = _current_proc_client_dir
    if not proc or proc.poll() is not None:
        return jsonify({"ok": False, "error": "No run is currently in progress."}), 409

    proc.terminate()
    config_runtime.write_progress(
        running_client_dir,
        stage="cancelled",
        message="Run cancelled. Partial results (if any) are shown below.",
        current_job=None,
    )
    return jsonify({"ok": True})


@app.post("/api/run")
def run_pipeline_route():
    payload = request.get_json(silent=True) or {}
    client_dir = _client_dir()
    config_preview = payload.get("config") or {}
    resume_text = payload.get("resumeText", "")

    tuned = bool(config_preview.get("TUNED"))
    tuned_hash = str(config_preview.get("TUNED_RESUME_HASH") or "")
    if not tuned or tuned_hash != config_runtime.resume_fingerprint(resume_text):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "Tune from resume before running the pipeline "
                    "(it hasn't been tuned yet, or your resume changed since the last tune).",
                }
            ),
            400,
        )

    ready, error_response = _ensure_llm_backend_ready(config_preview)
    if not ready:
        return error_response

    if not _run_lock.acquire(blocking=False):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "A pipeline run is already in progress on this server. Try again shortly.",
                }
            ),
            409,
        )

    try:
        config_runtime.persist_resume_text(payload.get("resumeText", ""), client_dir)
        config = config_runtime.save_config(payload.get("config", {}), client_dir)
        config_runtime.reset_progress(client_dir)

        env = {**os.environ, "JOB_SIPHON_CLIENT_DIR": str(client_dir)}
        thread = threading.Thread(
            target=_run_pipeline_in_background, args=(client_dir, env), daemon=True
        )
        thread.start()
    except Exception:
        _run_lock.release()
        raise

    return jsonify({"ok": True, "started": True, "config": config})


@app.get("/api/progress")
def progress_route():
    return jsonify(config_runtime.read_progress(_client_dir()))


@app.get("/api/results")
def results_route():
    client_dir = _client_dir()
    config = config_runtime.load_config(client_dir)
    rows = _read_csv_rows(Path(config["APPLY_CSV_PATH"]))

    conn = _status_conn(client_dir)
    try:
        statuses = dict(conn.execute("SELECT url, status FROM job_status").fetchall())
        tailored = dict(conn.execute("SELECT url, resume_text FROM tailored_resume").fetchall())
    finally:
        conn.close()
    for row in rows:
        row["status"] = statuses.get(row.get("url"), "new")
        row["tailored_resume"] = tailored.get(row.get("url"), "")

    return jsonify({"results": rows})


@app.route("/")
def index():
    return send_from_directory(str(STATIC_DIR), "index.html")


@app.route("/<path:path>")
def static_files(path: str):
    return send_from_directory(str(STATIC_DIR), path)


if __name__ == "__main__":
    # 5000 collides with macOS's AirPlay Receiver on modern versions of macOS,
    # so this uses 5057 instead of the Flask-conventional default.
    app.run(host="0.0.0.0", port=5057, debug=False)
