from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import ollama

import constants

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "job_config.json"
DEFAULT_RESUME_PATH = ROOT / "resume.txt"


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    if isinstance(value, str):
        pieces = []
        for part in re.split(r"\r?\n|,", value):
            cleaned = part.strip()
            if cleaned:
                pieces.append(cleaned)
        return pieces
    return [str(value).strip()]


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def get_default_config() -> dict[str, Any]:
    return {
        "OLLAMA_MODEL": getattr(constants, "OLLAMA_MODEL", "llama3.1"),
        "MIN_MATCH_SCORE": getattr(constants, "MIN_MATCH_SCORE", 50),
        "SEARCH_TERMS": [str(item) for item in getattr(constants, "SEARCH_TERMS", [])],
        "JOBSPY_LOCATIONS": [str(item) for item in getattr(constants, "JOBSPY_LOCATIONS", [])],
        "RESULTS_PER_SITE": getattr(constants, "RESULTS_PER_SITE", 100),
        "REQUESTS_PER_SECOND": getattr(constants, "REQUESTS_PER_SECOND", 0.4),
        "JOBSPY_SITES": [str(item) for item in getattr(constants, "JOBSPY_SITES", [])],
        "JOBSPY_COUNTRY": getattr(constants, "JOBSPY_COUNTRY", "USA"),
        "SCRAPER_TIMEOUT_SECS": getattr(constants, "SCRAPER_TIMEOUT_SECS", 120),
        "MAX_WORKERS_SCRAPE": getattr(constants, "MAX_WORKERS_SCRAPE", 6),
        "MAX_WORKERS_JOBSPY": getattr(constants, "MAX_WORKERS_JOBSPY", 3),
        "REQUEST_MAX_RETRIES": getattr(constants, "REQUEST_MAX_RETRIES", 3),
        "REQUEST_BACKOFF_BASE_SECS": getattr(constants, "REQUEST_BACKOFF_BASE_SECS", 1.5),
        "JOBSPY_SITE_PAUSE_RANGE_SECS": list(
            getattr(constants, "JOBSPY_SITE_PAUSE_RANGE_SECS", (0.15, 0.45))
        ),
        "MAX_JOBS_TO_SCORE": getattr(constants, "MAX_JOBS_TO_SCORE", 1500),
        "MAX_SCORING_SECONDS": getattr(constants, "MAX_SCORING_SECONDS", 28800),
        "RESUME_PATHS": [str(item) for item in getattr(constants, "RESUME_PATHS", ["resume.txt"])],
        "REMOTE_ONLY_SOURCES": [str(item) for item in getattr(constants, "REMOTE_ONLY_SOURCES", [])],
        "REMOTE_MODE_TERMS": [str(item) for item in getattr(constants, "REMOTE_MODE_TERMS", [])],
        "US_ONLY_TERMS": [str(item) for item in getattr(constants, "US_ONLY_TERMS", [])],
        "GLOBAL_REMOTE_TERMS": [str(item) for item in getattr(constants, "GLOBAL_REMOTE_TERMS", [])],
        "NON_US_COUNTRY_TERMS": [str(item) for item in getattr(constants, "NON_US_COUNTRY_TERMS", [])],
        "DIRECT_ROLE_TITLE_TERMS": [str(item) for item in getattr(constants, "DIRECT_ROLE_TITLE_TERMS", [])],
        "BLOCKED_TITLE_TERMS": [str(item) for item in getattr(constants, "BLOCKED_TITLE_TERMS", [])],
        "BLOCKED_TITLE_EXCEPTIONS": [str(item) for item in getattr(constants, "BLOCKED_TITLE_EXCEPTIONS", [])],
    }


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    config_path = Path(path or CONFIG_PATH)
    if not config_path.exists():
        return get_default_config()

    with config_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    config = get_default_config()
    config.update(raw)
    return config


def save_config(config: dict[str, Any], path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    config_path = Path(path or CONFIG_PATH)
    normalized = get_default_config()
    normalized.update(config)
    normalized["SEARCH_TERMS"] = _as_list(normalized.get("SEARCH_TERMS"))
    normalized["JOBSPY_LOCATIONS"] = _as_list(normalized.get("JOBSPY_LOCATIONS"))
    normalized["JOBSPY_SITES"] = _as_list(normalized.get("JOBSPY_SITES"))
    normalized["REMOTE_ONLY_SOURCES"] = _as_list(normalized.get("REMOTE_ONLY_SOURCES"))
    normalized["US_ONLY_TERMS"] = _as_list(normalized.get("US_ONLY_TERMS"))
    normalized["GLOBAL_REMOTE_TERMS"] = _as_list(normalized.get("GLOBAL_REMOTE_TERMS"))
    normalized["NON_US_COUNTRY_TERMS"] = _as_list(normalized.get("NON_US_COUNTRY_TERMS"))
    normalized["DIRECT_ROLE_TITLE_TERMS"] = _as_list(normalized.get("DIRECT_ROLE_TITLE_TERMS"))
    normalized["BLOCKED_TITLE_TERMS"] = _as_list(normalized.get("BLOCKED_TITLE_TERMS"))
    normalized["BLOCKED_TITLE_EXCEPTIONS"] = _as_list(normalized.get("BLOCKED_TITLE_EXCEPTIONS"))
    normalized["RESUME_PATHS"] = _as_list(normalized.get("RESUME_PATHS"))

    normalized["MIN_MATCH_SCORE"] = _as_int(normalized.get("MIN_MATCH_SCORE"), 50)
    normalized["RESULTS_PER_SITE"] = _as_int(normalized.get("RESULTS_PER_SITE"), 100)
    normalized["SCRAPER_TIMEOUT_SECS"] = _as_int(normalized.get("SCRAPER_TIMEOUT_SECS"), 120)
    normalized["MAX_WORKERS_SCRAPE"] = _as_int(normalized.get("MAX_WORKERS_SCRAPE"), 6)
    normalized["MAX_WORKERS_JOBSPY"] = _as_int(normalized.get("MAX_WORKERS_JOBSPY"), 3)
    normalized["REQUEST_MAX_RETRIES"] = _as_int(normalized.get("REQUEST_MAX_RETRIES"), 3)
    normalized["MAX_JOBS_TO_SCORE"] = _as_int(normalized.get("MAX_JOBS_TO_SCORE"), 1500)
    normalized["MAX_SCORING_SECONDS"] = _as_int(normalized.get("MAX_SCORING_SECONDS"), 28800)
    normalized["REQUESTS_PER_SECOND"] = _as_float(normalized.get("REQUESTS_PER_SECOND"), 0.4)
    normalized["REQUEST_BACKOFF_BASE_SECS"] = _as_float(normalized.get("REQUEST_BACKOFF_BASE_SECS"), 1.5)

    with config_path.open("w", encoding="utf-8") as handle:
        json.dump(normalized, handle, indent=2)

    return normalized


def apply_runtime_config(config: dict[str, Any]) -> dict[str, Any]:
    normalized = save_config(config)
    for key, value in normalized.items():
        if key.startswith("resume"):
            continue
        if hasattr(constants, key):
            setattr(constants, key, value)
    if normalized.get("RESUME_PATHS"):
        constants.RESUME_PATHS = normalized["RESUME_PATHS"]
    return normalized


def load_runtime_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    config = load_config(path)
    return apply_runtime_config(config)


def read_resume_text(path: str | os.PathLike[str] | None = None) -> str:
    resume_path = Path(path or constants.RESUME_PATHS[0] if getattr(constants, "RESUME_PATHS", None) else DEFAULT_RESUME_PATH)
    if not resume_path.exists():
        return ""
    return resume_path.read_text(encoding="utf-8")


def persist_resume_text(resume_text: str, path: str | os.PathLike[str] | None = None) -> str:
    resume_path = Path(path or DEFAULT_RESUME_PATH)
    if not resume_path.is_absolute():
        resume_path = ROOT / resume_path
    resume_path.write_text(resume_text or "", encoding="utf-8")
    if not getattr(constants, "RESUME_PATHS", None):
        constants.RESUME_PATHS = [str(resume_path.name)]
    return str(resume_path)


def tune_config_from_resume(resume_text: str, model: str | None = None) -> dict[str, Any]:
    config = load_runtime_config()
    selected_model = model or config.get("OLLAMA_MODEL", "llama3.1")
    prompt = f"""
You are tuning a job-search configuration for a candidate based on their resume.
Return only valid JSON with the following top-level keys:
- OLLAMA_MODEL
- MIN_MATCH_SCORE
- RESULTS_PER_SITE
- MAX_JOBS_TO_SCORE
- MAX_WORKERS_JOBSPY
- MAX_WORKERS_SCRAPE
- SCRAPER_TIMEOUT_SECS
- SEARCH_TERMS
- JOBSPY_LOCATIONS
- JOBSPY_SITES
- REMOTE_ONLY_SOURCES
- US_ONLY_TERMS
- GLOBAL_REMOTE_TERMS
- NON_US_COUNTRY_TERMS
- DIRECT_ROLE_TITLE_TERMS
- BLOCKED_TITLE_TERMS
- BLOCKED_TITLE_EXCEPTIONS

The candidate resume is:
{resume_text}

The current configuration is:
{json.dumps(config, indent=2)}

Focus on roles that fit the resume, keep the keywords broad enough to avoid missing good opportunities, and keep the filters conservative so the search still finds strong opportunities.
"""
    response = ollama.chat(
        model=selected_model,
        messages=[{"role": "user", "content": prompt}],
    )
    content = response.get("message", {}).get("content", "")
    if "```json" in content:
        content = content.split("```json", 1)[1].split("```", 1)[0]
    elif "```" in content:
        content = content.split("```", 1)[1].split("```", 1)[0]
    payload = json.loads(content)
    payload = {k: v for k, v in payload.items() if k in config}
    payload["OLLAMA_MODEL"] = payload.get("OLLAMA_MODEL", selected_model)
    return apply_runtime_config(payload)


load_runtime_config()
