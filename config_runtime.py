from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import anthropic
import ollama
import openai
from dotenv import load_dotenv

import constants

ROOT = Path(__file__).resolve().parent

# Picks up GEMINI_API_KEY (and anything else an operator wants to set) from a
# .env file at the repo root, so the Gemini key doesn't have to live in a
# per-client config.json. Doesn't override a variable already set in the
# real environment.
load_dotenv(ROOT / ".env")

# Google's OpenAI-compatible endpoint -- lets the Gemini provider reuse the
# same request/response handling as LLM_PROVIDER == "openai_compatible"
# below, just pointed at a fixed base URL with its own model/key fields.
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

_VALID_JOBSPY_JOB_TYPES = {"fulltime", "parttime", "contract", "internship"}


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


def _as_list_of_lists(value: Any) -> list[list[str]]:
    if not isinstance(value, list):
        return []
    return [_as_list(group) for group in value if _as_list(group)]


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def resume_fingerprint(resume_text: str) -> str:
    """Stable hash of a resume's text, used to tell whether SCORING_RUBRIC
    (and the rest of the tuned config) was actually generated from the
    resume a run is about to use, or is stale from an earlier paste.
    """
    return hashlib.sha256((resume_text or "").strip().encode("utf-8")).hexdigest()


def resolve_client_dir(client_dir: str | os.PathLike[str] | None) -> Path:
    """Resolves the working directory for a client's config/resume/output.

    Defaults to the repo root so direct CLI use (`python main.py`, `make run`)
    keeps behaving exactly as before, with no env var or UI involved.
    """
    base = Path(client_dir) if client_dir else Path(os.environ.get("JOB_SIPHON_CLIENT_DIR", ROOT))
    if not base.is_absolute():
        base = ROOT / base
    return base


def get_default_config(client_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    resolved = resolve_client_dir(client_dir)
    output_dir = resolved / "output"
    default_provider = getattr(constants, "LLM_PROVIDER", None)
    if default_provider not in ("ollama", "claude", "gemini", "openai_compatible"):
        # Legacy installs only ever set USE_CLAUDE -- derive a sensible
        # LLM_PROVIDER from it so old configs keep behaving the same way.
        default_provider = "claude" if getattr(constants, "USE_CLAUDE", False) else "ollama"

    return {
        "OLLAMA_MODEL": getattr(constants, "OLLAMA_MODEL", "llama3.1"),
        "LLM_PROVIDER": default_provider,
        "USE_CLAUDE": bool(getattr(constants, "USE_CLAUDE", False)),
        "CLAUDE_API_KEY": getattr(constants, "CLAUDE_API_KEY", ""),
        "CLAUDE_MODEL": getattr(constants, "CLAUDE_MODEL", "claude-opus-5"),
        # Falls back to a .env-provided GEMINI_API_KEY (see load_dotenv above)
        # so the key doesn't have to be pasted into the UI/config.json.
        "GEMINI_API_KEY": getattr(constants, "GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", ""),
        "GEMINI_MODEL": getattr(constants, "GEMINI_MODEL", "gemini-3-flash"),
        "OPENAI_COMPAT_BASE_URL": getattr(
            constants, "OPENAI_COMPAT_BASE_URL", "http://localhost:3001/v1"
        ),
        "OPENAI_COMPAT_API_KEY": getattr(constants, "OPENAI_COMPAT_API_KEY", ""),
        "OPENAI_COMPAT_MODEL": getattr(constants, "OPENAI_COMPAT_MODEL", ""),
        "MIN_MATCH_SCORE": getattr(constants, "MIN_MATCH_SCORE", 50),
        "SEARCH_TERMS": [str(item) for item in getattr(constants, "SEARCH_TERMS", [])],
        "JOBSPY_LOCATIONS": [str(item) for item in getattr(constants, "JOBSPY_LOCATIONS", [])],
        "RESULTS_PER_SITE": getattr(constants, "RESULTS_PER_SITE", 100),
        "REQUESTS_PER_SECOND": getattr(constants, "REQUESTS_PER_SECOND", 0.4),
        "JOBSPY_SITES": [str(item) for item in getattr(constants, "JOBSPY_SITES", [])],
        "JOBSPY_COUNTRY": getattr(constants, "JOBSPY_COUNTRY", "USA"),
        "INCLUDE_REMOTE": bool(getattr(constants, "INCLUDE_REMOTE", True)),
        "REMOTE_ONLY": bool(getattr(constants, "REMOTE_ONLY", False)),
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
        "REMOTE_ONLY_SOURCES": [str(item) for item in getattr(constants, "REMOTE_ONLY_SOURCES", [])],
        "REMOTE_MODE_TERMS": [str(item) for item in getattr(constants, "REMOTE_MODE_TERMS", [])],
        "US_ONLY_TERMS": [str(item) for item in getattr(constants, "US_ONLY_TERMS", [])],
        "GLOBAL_REMOTE_TERMS": [str(item) for item in getattr(constants, "GLOBAL_REMOTE_TERMS", [])],
        "NON_US_COUNTRY_TERMS": [str(item) for item in getattr(constants, "NON_US_COUNTRY_TERMS", [])],
        "DIRECT_ROLE_TITLE_TERMS": [str(item) for item in getattr(constants, "DIRECT_ROLE_TITLE_TERMS", [])],
        "BLOCKED_TITLE_TERMS": [str(item) for item in getattr(constants, "BLOCKED_TITLE_TERMS", [])],
        "BLOCKED_TITLE_EXCEPTIONS": [str(item) for item in getattr(constants, "BLOCKED_TITLE_EXCEPTIONS", [])],
        # Companies to hard-exclude regardless of fit -- see
        # jobs_core._BLOCKED_COMPANY_RE / main.is_blocked_company.
        "BLOCKED_COMPANIES": sorted(str(item) for item in getattr(constants, "BLOCKED_COMPANIES", [])),
        # Direct-from-ATS target companies (see jobs_core.scrape_greenhouse /
        # scrape_lever). Regenerated per candidate by tune_config_from_resume.
        "TARGET_COMPANY_BOARD_TOKENS": [
            str(item) for item in getattr(constants, "TARGET_COMPANY_BOARD_TOKENS", [])
        ],
        # Optional JobSpy fetch filters -- see jobs_core.scrape_jobspy_combo.
        "JOBSPY_JOB_TYPE": [str(item) for item in getattr(constants, "JOBSPY_JOB_TYPE", [])],
        "JOBSPY_MAX_POSTING_AGE_DAYS": getattr(constants, "JOBSPY_MAX_POSTING_AGE_DAYS", 0),
        # Optional annual salary floor/ceiling -- see main.passes_salary_filter.
        "SALARY_MIN": getattr(constants, "SALARY_MIN", 0),
        "SALARY_MAX": getattr(constants, "SALARY_MAX", 0),
        # Candidate-specific scoring judgment used by every per-job LLM grading
        # call (see main.py:score_with_ollama). Regenerated per candidate by
        # tune_config_from_resume below; this is just the bootstrap default.
        "SCORING_RUBRIC": getattr(constants, "SCORING_RUBRIC", ""),
        # Whether SCORING_RUBRIC (and the other tuned fields below) actually
        # came from a validated "tune from resume" pass, and a fingerprint of
        # the resume text it was tuned against -- see tune_config_from_resume
        # and ui_server.run_pipeline_route, which refuses to run the pipeline
        # until both are current for the resume text being submitted.
        "TUNED": False,
        "TUNED_RESUME_HASH": "",
        # ── Heuristic fit-scoring/filtering terms (see jobs_core.passes_stack_filter
        # and main.heuristic_fit_adjustment/role_signal_score). These used to be
        # hardcoded for a single candidate; they're now regenerated per resume by
        # tune_config_from_resume so scoring reflects the pasted candidate's actual
        # stack/domain instead of a stale, unrelated profile.
        "STACK_MATCH_TERMS": [str(item) for item in getattr(constants, "STACK_MATCH_TERMS", [])],
        "INCOMPATIBLE_STACK_SIGNALS": [
            [str(t) for t in group] for group in getattr(constants, "INCOMPATIBLE_STACK_SIGNALS", [])
        ],
        "STACK_FREQUENCY_BLOCK_TERMS": [
            str(item) for item in getattr(constants, "STACK_FREQUENCY_BLOCK_TERMS", [])
        ],
        "TECH_CONTEXT_TERMS": [str(item) for item in getattr(constants, "TECH_CONTEXT_TERMS", [])],
        "PEOPLE_FORWARD_TERMS": [str(item) for item in getattr(constants, "PEOPLE_FORWARD_TERMS", [])],
        "SAAS_EDTECH_SIGNAL_TERMS": [
            str(item) for item in getattr(constants, "SAAS_EDTECH_SIGNAL_TERMS", [])
        ],
        "PROGRAM_BUILDER_SIGNAL_TERMS": [
            str(item) for item in getattr(constants, "PROGRAM_BUILDER_SIGNAL_TERMS", [])
        ],
        "TARGET_EMPLOYER_TERMS": [str(item) for item in getattr(constants, "TARGET_EMPLOYER_TERMS", [])],
        # Drives build_experience_regexes() -> PREFERRED_EXPERIENCE_RE /
        # EXPERIENCE_HARD_BLOCK_RE, applied in apply_runtime_config below.
        "CANDIDATE_YEARS_EXPERIENCE": getattr(constants, "CANDIDATE_YEARS_EXPERIENCE", 12),
        # Output/dedupe paths are part of the tunable config so each client's
        # subprocess run writes/reads its own files (see apply_runtime_config,
        # which setattrs any key that matches a constants.py attribute name).
        "DB_PATH": str(resolved / "seen_jobs.db"),
        "APPLY_MD_PATH": str(output_dir / "apply_list.md"),
        "APPLY_CSV_PATH": str(output_dir / "apply_list.csv"),
        "MASTER_MD_PATH": str(output_dir / "master_list.md"),
        "MASTER_CSV_PATH": str(output_dir / "master_list.csv"),
    }


def _config_path(client_dir: str | os.PathLike[str] | None) -> Path:
    return resolve_client_dir(client_dir) / "config.json"


def _resume_path(client_dir: str | os.PathLike[str] | None) -> Path:
    return resolve_client_dir(client_dir) / "resume.txt"


def _progress_path(client_dir: str | os.PathLike[str] | None) -> Path:
    return resolve_client_dir(client_dir) / "progress.json"


def read_progress(client_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    path = _progress_path(client_dir)
    if not path.exists():
        return {"stage": "idle"}
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, OSError):
        return {"stage": "idle"}


def write_progress(
    client_dir: str | os.PathLike[str] | None = None, **fields: Any
) -> dict[str, Any]:
    """Merges `fields` into the client's progress.json, written atomically.

    Called frequently (once per job scored) from a single-threaded pipeline
    subprocess, so the only concurrency concern is a reader (the Flask
    process) seeing a half-written file -- avoided by writing to a temp file
    and renaming into place.
    """
    path = _progress_path(client_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    current = read_progress(client_dir)
    current.update(fields)
    current["updated_at"] = time.time()
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(current, handle)
    tmp.replace(path)
    return current


def reset_progress(client_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    payload = {
        "stage": "starting",
        "message": "Starting…",
        "scraped_count": 0,
        "filtered_count": 0,
        "filter_breakdown": None,
        "to_score_total": 0,
        "scored_count": 0,
        "qualified_count": 0,
        "maybe_count": 0,
        "current_job": None,
        "error": None,
        "updated_at": time.time(),
    }
    path = _progress_path(client_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    tmp.replace(path)
    return payload


def load_config(client_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    config_path = _config_path(client_dir)
    if not config_path.exists():
        return get_default_config(client_dir)

    with config_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    config = get_default_config(client_dir)
    config.update(raw)
    return config


def save_config(
    config: dict[str, Any], client_dir: str | os.PathLike[str] | None = None
) -> dict[str, Any]:
    resolved = resolve_client_dir(client_dir)
    config_path = _config_path(resolved)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    (resolved / "output").mkdir(parents=True, exist_ok=True)

    normalized = get_default_config(resolved)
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
    normalized["BLOCKED_COMPANIES"] = _as_list(normalized.get("BLOCKED_COMPANIES"))
    normalized["TARGET_COMPANY_BOARD_TOKENS"] = [
        t.lower() for t in _as_list(normalized.get("TARGET_COMPANY_BOARD_TOKENS"))
    ]
    normalized["JOBSPY_JOB_TYPE"] = [
        t for t in dict.fromkeys(x.lower() for x in _as_list(normalized.get("JOBSPY_JOB_TYPE")))
        if t in _VALID_JOBSPY_JOB_TYPES
    ]
    normalized["JOBSPY_MAX_POSTING_AGE_DAYS"] = max(
        0, _as_int(normalized.get("JOBSPY_MAX_POSTING_AGE_DAYS"), 0)
    )
    normalized["SALARY_MIN"] = max(0, _as_int(normalized.get("SALARY_MIN"), 0))
    normalized["SALARY_MAX"] = max(0, _as_int(normalized.get("SALARY_MAX"), 0))
    normalized["SCORING_RUBRIC"] = str(normalized.get("SCORING_RUBRIC") or "")
    normalized["TUNED"] = bool(normalized.get("TUNED", False))
    normalized["TUNED_RESUME_HASH"] = str(normalized.get("TUNED_RESUME_HASH") or "")
    normalized["STACK_MATCH_TERMS"] = _as_list(normalized.get("STACK_MATCH_TERMS"))
    normalized["INCOMPATIBLE_STACK_SIGNALS"] = _as_list_of_lists(normalized.get("INCOMPATIBLE_STACK_SIGNALS"))
    normalized["STACK_FREQUENCY_BLOCK_TERMS"] = _as_list(normalized.get("STACK_FREQUENCY_BLOCK_TERMS"))
    normalized["TECH_CONTEXT_TERMS"] = _as_list(normalized.get("TECH_CONTEXT_TERMS"))
    normalized["PEOPLE_FORWARD_TERMS"] = _as_list(normalized.get("PEOPLE_FORWARD_TERMS"))
    normalized["SAAS_EDTECH_SIGNAL_TERMS"] = _as_list(normalized.get("SAAS_EDTECH_SIGNAL_TERMS"))
    normalized["PROGRAM_BUILDER_SIGNAL_TERMS"] = _as_list(normalized.get("PROGRAM_BUILDER_SIGNAL_TERMS"))
    normalized["TARGET_EMPLOYER_TERMS"] = _as_list(normalized.get("TARGET_EMPLOYER_TERMS"))
    normalized["CANDIDATE_YEARS_EXPERIENCE"] = _as_int(normalized.get("CANDIDATE_YEARS_EXPERIENCE"), 12)
    normalized["INCLUDE_REMOTE"] = bool(normalized.get("INCLUDE_REMOTE", True))
    normalized["REMOTE_ONLY"] = bool(normalized.get("REMOTE_ONLY", False))
    provider = str(normalized.get("LLM_PROVIDER") or "").strip().lower()
    if provider not in ("ollama", "claude", "gemini", "openai_compatible"):
        provider = "claude" if normalized.get("USE_CLAUDE") else "ollama"
    normalized["LLM_PROVIDER"] = provider
    # Kept in sync for backward compatibility with anything still reading
    # the old boolean directly (and with existing data/clients/*/config.json).
    normalized["USE_CLAUDE"] = provider == "claude"
    normalized["CLAUDE_API_KEY"] = str(normalized.get("CLAUDE_API_KEY") or "").strip()
    normalized["CLAUDE_MODEL"] = str(normalized.get("CLAUDE_MODEL") or "").strip() or "claude-opus-5"
    normalized["GEMINI_API_KEY"] = (
        str(normalized.get("GEMINI_API_KEY") or "").strip() or os.environ.get("GEMINI_API_KEY", "")
    )
    normalized["GEMINI_MODEL"] = str(normalized.get("GEMINI_MODEL") or "").strip() or "gemini-3-flash"
    normalized["OPENAI_COMPAT_BASE_URL"] = (
        str(normalized.get("OPENAI_COMPAT_BASE_URL") or "").strip().rstrip("/")
        or "http://localhost:3001/v1"
    )
    normalized["OPENAI_COMPAT_API_KEY"] = str(normalized.get("OPENAI_COMPAT_API_KEY") or "").strip()
    normalized["OPENAI_COMPAT_MODEL"] = str(normalized.get("OPENAI_COMPAT_MODEL") or "").strip()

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

    # Output/DB paths always stay pinned to this client's directory -- never
    # let a client-supplied payload redirect writes elsewhere on disk.
    output_dir = resolved / "output"
    normalized["DB_PATH"] = str(resolved / "seen_jobs.db")
    normalized["APPLY_MD_PATH"] = str(output_dir / "apply_list.md")
    normalized["APPLY_CSV_PATH"] = str(output_dir / "apply_list.csv")
    normalized["MASTER_MD_PATH"] = str(output_dir / "master_list.md")
    normalized["MASTER_CSV_PATH"] = str(output_dir / "master_list.csv")

    with config_path.open("w", encoding="utf-8") as handle:
        json.dump(normalized, handle, indent=2)

    return normalized


def apply_runtime_config(
    config: dict[str, Any], client_dir: str | os.PathLike[str] | None = None
) -> dict[str, Any]:
    normalized = save_config(config, client_dir)
    for key, value in normalized.items():
        if hasattr(constants, key):
            setattr(constants, key, value)

    # PREFERRED_EXPERIENCE_RE / EXPERIENCE_HARD_BLOCK_RE aren't JSON-serializable
    # config values -- rebuild them from the resume-derived years figure instead
    # of storing compiled regex in config.json.
    constants.PREFERRED_EXPERIENCE_RE, constants.EXPERIENCE_HARD_BLOCK_RE = (
        constants.build_experience_regexes(normalized.get("CANDIDATE_YEARS_EXPERIENCE", 12))
    )
    return normalized


def load_runtime_config(client_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    config = load_config(client_dir)
    return apply_runtime_config(config, client_dir)


def read_resume_text(client_dir: str | os.PathLike[str] | None = None) -> str:
    resume_path = _resume_path(client_dir)
    if not resume_path.exists():
        return ""
    return resume_path.read_text(encoding="utf-8")


def persist_resume_text(
    resume_text: str, client_dir: str | os.PathLike[str] | None = None
) -> str:
    resume_path = _resume_path(client_dir)
    resume_path.parent.mkdir(parents=True, exist_ok=True)
    resume_path.write_text(resume_text or "", encoding="utf-8")
    return str(resume_path)


_TUNE_KEYS = (
    "SEARCH_TERMS",
    "JOBSPY_LOCATIONS",
    "DIRECT_ROLE_TITLE_TERMS",
    "BLOCKED_TITLE_TERMS",
    "BLOCKED_TITLE_EXCEPTIONS",
    "SCORING_RUBRIC",
    # ── Heuristic fit-scoring/filtering terms. Previously hardcoded for a
    # single candidate (see jobs_core.passes_stack_filter and
    # main.heuristic_fit_adjustment/role_signal_score); now resume-derived so
    # scoring/filtering matches whoever's resume was actually pasted in.
    "STACK_MATCH_TERMS",
    "INCOMPATIBLE_STACK_SIGNALS",
    "STACK_FREQUENCY_BLOCK_TERMS",
    "TECH_CONTEXT_TERMS",
    "PEOPLE_FORWARD_TERMS",
    "SAAS_EDTECH_SIGNAL_TERMS",
    "PROGRAM_BUILDER_SIGNAL_TERMS",
    "TARGET_EMPLOYER_TERMS",
    "CANDIDATE_YEARS_EXPERIENCE",
    # Direct-from-ATS target companies (see jobs_core.scrape_greenhouse /
    # scrape_lever). Previously hardcoded to one candidate's target industry
    # regardless of whose resume was pasted in.
    "TARGET_COMPANY_BOARD_TOKENS",
)


_TUNE_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "SEARCH_TERMS": {"type": "array", "items": {"type": "string"}},
        "JOBSPY_LOCATIONS": {"type": "array", "items": {"type": "string"}},
        "DIRECT_ROLE_TITLE_TERMS": {"type": "array", "items": {"type": "string"}},
        "BLOCKED_TITLE_TERMS": {"type": "array", "items": {"type": "string"}},
        "BLOCKED_TITLE_EXCEPTIONS": {"type": "array", "items": {"type": "string"}},
        "SCORING_RUBRIC": {"type": "string"},
        "STACK_MATCH_TERMS": {"type": "array", "items": {"type": "string"}},
        "INCOMPATIBLE_STACK_SIGNALS": {
            "type": "array",
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "STACK_FREQUENCY_BLOCK_TERMS": {"type": "array", "items": {"type": "string"}},
        "TECH_CONTEXT_TERMS": {"type": "array", "items": {"type": "string"}},
        "PEOPLE_FORWARD_TERMS": {"type": "array", "items": {"type": "string"}},
        "SAAS_EDTECH_SIGNAL_TERMS": {"type": "array", "items": {"type": "string"}},
        "PROGRAM_BUILDER_SIGNAL_TERMS": {"type": "array", "items": {"type": "string"}},
        "TARGET_EMPLOYER_TERMS": {"type": "array", "items": {"type": "string"}},
        "CANDIDATE_YEARS_EXPERIENCE": {"type": "integer"},
        "TARGET_COMPANY_BOARD_TOKENS": {"type": "array", "items": {"type": "string"}},
    },
    "required": list(_TUNE_KEYS),
    "additionalProperties": False,
}


def _tune_prompt(resume_text: str) -> str:
    return f"""
You are tuning a job-search configuration for a candidate based on their resume.
Generate every field below FRESH from the resume content — do not reuse or
adapt any previous candidate's job titles, rubric, or wording. Every value
must be traceable to something actually in this resume.

The candidate resume is:
{resume_text}

Return JSON with exactly these keys:
- SEARCH_TERMS: array of job title strings to search for. Cast a reasonably wide net
  across titles the candidate is realistically qualified for, based on their actual
  experience and seniority in the resume.
- JOBSPY_LOCATIONS: array of city/region strings (e.g. "Austin, TX") ONLY if the resume
  states a specific on-site/hybrid location preference or current base. If the resume
  doesn't indicate any location constraint, return an empty array — remote-first search
  is handled separately and does not need city entries.
- DIRECT_ROLE_TITLE_TERMS: array of lowercase title strings that count as a direct match
  for this candidate's target roles (a subset/variant of SEARCH_TERMS, lowercase).
- BLOCKED_TITLE_TERMS: array of lowercase title keywords that should hard-exclude a
  posting for this candidate (e.g. seniority levels or role types clearly above or
  unrelated to what the resume supports). Keep this short and conservative.
- BLOCKED_TITLE_EXCEPTIONS: array of lowercase title phrases that must NOT be excluded
  even though they contain one of the BLOCKED_TITLE_TERMS words above -- e.g. if
  BLOCKED_TITLE_TERMS blocks "director" generally but this candidate's actual target
  roles include a title like "director of customer education" that is really an IC/
  working-lead role in their field, list it here so it survives the block. Return an
  empty array if none of BLOCKED_TITLE_TERMS overlaps with this candidate's own target
  titles.
- SCORING_RUBRIC: a single string, written in the following structure, used verbatim as
  the grading rubric for every job this candidate's search evaluates:
  1. "CANDIDATE BACKGROUND:" — a few factual bullet points summarizing the candidate's
     experience, core skills, and seniority level, drawn only from the resume content.
  2. "KNOCKOUT CRITERIA (SCORE 0-40):" — numbered conditions that should hard-block a
     posting as unrealistic or a bad fit for this specific candidate (e.g. requires a
     degree/certification the candidate doesn't have with no experience-equivalent
     clause, wrong seniority scope, or a fundamentally different field).
  3. "IDEAL FIT (SCORE 70-100):" — bullet points describing what an excellent match
     looks like for this candidate specifically.
  4. "STEPPING-STONE / ADJACENT ROLES (SCORE 60-80):" — bullet points describing
     adjacent or slightly-lower-scope roles that should NOT be penalized as lesser fits.
  Write in a plain, objective recruiter-brief voice. Do not invent facts not supported
  by the resume. Do not mention the candidate's name.
- STACK_MATCH_TERMS: array of lowercase tools/technologies/platforms the resume shows
  direct hands-on experience with (programming languages, frameworks, or named software
  depending on the field). A posting mentioning any of these should always be considered
  worth evaluating. Return an empty array if the resume shows no distinct toolset.
- INCOMPATIBLE_STACK_SIGNALS: array of arrays of lowercase terms. Each inner array is a
  group of terms that, if ALL appear together in a posting, signal a fundamentally
  incompatible tech stack/domain for this candidate (e.g. a Ruby-only shop for a
  candidate with no Ruby experience). Only include groups you're confident represent a
  real mismatch. Return an empty array if this candidate's field has no meaningful
  "incompatible stack" concept (most non-technical fields).
- STACK_FREQUENCY_BLOCK_TERMS: array of single lowercase terms that, if a posting
  mentions one 3+ times, signals the role is dominated by a technology/domain
  incompatible with this candidate. Return an empty array if not applicable.
- TECH_CONTEXT_TERMS: array of lowercase domain words (industry, product type,
  methodology) that confirm a role with a fuzzy/soft title match is actually in this
  candidate's real domain, not just a coincidental title overlap.
- PEOPLE_FORWARD_TERMS: array of lowercase terms indicating client-facing, stakeholder-
  facing, or cross-functional work. Only populate this meaningfully if the resume
  actually shows this kind of work; otherwise return an empty array.
- SAAS_EDTECH_SIGNAL_TERMS: array of lowercase terms signaling a posting is in this
  candidate's specific industry/product niche (as shown by the resume) — not
  necessarily SaaS or EdTech specifically, name the field's own equivalent.
- PROGRAM_BUILDER_SIGNAL_TERMS: array of lowercase phrases signaling "build/own
  something from 0 to 1" language in a posting. Only populate if the resume shows
  founding/greenfield/build-from-scratch experience; otherwise return an empty array.
- TARGET_EMPLOYER_TERMS: array of lowercase company-name fragments for companies in this
  candidate's specific target industry or company stage, ONLY if the resume gives a
  clear enough signal to name real companies with confidence. Return an empty array
  rather than guessing.
- CANDIDATE_YEARS_EXPERIENCE: integer, total years of relevant professional experience
  inferred from the resume. Used only to calibrate which experience-requirement language
  in postings reads as a good fit vs. out of reach — do not write regex, just the number.
- TARGET_COMPANY_BOARD_TOKENS: array of lowercase company-name slugs (the short name used
  in a company's own URL or careers-page slug, e.g. "asana" for asana.com/jobs) for real
  companies you're confident are strong fits for this candidate's target industry or
  company stage. These are queried directly against each company's own careers API, so
  only include companies you can name with confidence from the resume's industry/domain
  signals -- return an empty array rather than guessing at unfamiliar or generic names.

Keep SEARCH_TERMS and DIRECT_ROLE_TITLE_TERMS broad enough to avoid missing good
opportunities, and keep BLOCKED_TITLE_TERMS conservative so the search doesn't drop
strong opportunities. For every array field above, prefer an empty array over a
speculative guess not grounded in the resume text.
"""


def _tune_with_ollama(resume_text: str, model: str) -> dict[str, Any]:
    response = ollama.chat(
        model=model,
        messages=[{"role": "user", "content": _tune_prompt(resume_text)}],
        format=_TUNE_JSON_SCHEMA,
    )
    content = response.get("message", {}).get("content", "")
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        text = content
        if "```json" in text:
            text = text.split("```json", 1)[1].split("```", 1)[0]
        elif "```" in text:
            text = text.split("```", 1)[1].split("```", 1)[0]
        return json.loads(text)


def _tune_with_claude(resume_text: str, model: str, api_key: str) -> dict[str, Any]:
    client = anthropic.Anthropic(api_key=api_key)
    request_kwargs: dict[str, Any] = {
        "model": model or "claude-opus-5",
        "max_tokens": 4096,
        "messages": [{"role": "user", "content": _tune_prompt(resume_text)}],
        "output_config": {"format": {"type": "json_schema", "schema": _TUNE_JSON_SCHEMA}},
    }
    if request_kwargs["model"] in ("claude-opus-5", "claude-sonnet-5"):
        request_kwargs["thinking"] = {"type": "disabled"}

    response = client.messages.create(**request_kwargs)
    if response.stop_reason == "refusal":
        raise ValueError("Claude declined to tune the configuration (safety refusal)")
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)


def _tune_with_openai_compatible(
    resume_text: str, model: str, base_url: str, api_key: str
) -> dict[str, Any]:
    client = openai.OpenAI(base_url=base_url, api_key=api_key or "not-needed")
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[{"role": "user", "content": _tune_prompt(resume_text)}],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or ""
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(content[start : end + 1])


# A weak/local model can return a rubric that's valid JSON (satisfies
# _TUNE_JSON_SCHEMA) but has no actual grading content in it -- e.g. just a
# bare "CANDIDATE BACKGROUND:" header. That silently leaves every job scored
# with no real fit criteria to grade against. These checks catch that before
# it's saved.
_MIN_RUBRIC_CHARS = 400
_REQUIRED_RUBRIC_SECTIONS = ("KNOCKOUT", "IDEAL FIT")


def _validate_tuned_rubric(rubric: str) -> None:
    text = (rubric or "").strip()
    if len(text) < _MIN_RUBRIC_CHARS:
        raise ValueError(
            "Tuning produced an incomplete scoring rubric (too short to contain "
            "real grading criteria)."
        )
    missing = [s for s in _REQUIRED_RUBRIC_SECTIONS if s not in text.upper()]
    if missing:
        raise ValueError(
            "Tuning produced a scoring rubric missing required sections: "
            f"{', '.join(missing)}."
        )


def _run_tune(
    provider: str, resume_text: str, config: dict[str, Any], model: str | None
) -> dict[str, Any]:
    if provider == "claude":
        selected_model = model or config.get("CLAUDE_MODEL", "claude-opus-5")
        return _tune_with_claude(resume_text, selected_model, config.get("CLAUDE_API_KEY", ""))
    if provider == "gemini":
        selected_model = model or config.get("GEMINI_MODEL", "gemini-3-flash")
        return _tune_with_openai_compatible(
            resume_text, selected_model, GEMINI_BASE_URL, config.get("GEMINI_API_KEY", "")
        )
    if provider == "openai_compatible":
        selected_model = model or config.get("OPENAI_COMPAT_MODEL", "")
        return _tune_with_openai_compatible(
            resume_text,
            selected_model,
            config.get("OPENAI_COMPAT_BASE_URL", "http://localhost:3001/v1"),
            config.get("OPENAI_COMPAT_API_KEY", ""),
        )
    selected_model = model or config.get("OLLAMA_MODEL", "llama3.1")
    return _tune_with_ollama(resume_text, selected_model)


def tune_config_from_resume(
    resume_text: str,
    config: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any]:
    """Asks the LLM (per config.LLM_PROVIDER) to propose config +
    scoring-rubric updates from a resume.

    Only touches the fields that are genuinely resume-derived (target titles,
    optional target cities, titles to avoid, and the scoring rubric used by
    every per-job LLM grading call in main.py:score_job). Everything else —
    model choice, worker counts, remote/country toggles, thresholds — is
    either a fixed technical default or an explicit UI control, and is left
    untouched here so tuning can't silently override a user's choice.

    Raises ValueError if the resulting rubric still looks incomplete after
    one retry (tuning calls are non-deterministic, so a single thin result
    isn't necessarily the model's best attempt).
    """
    provider = config.get("LLM_PROVIDER") or ("claude" if config.get("USE_CLAUDE") else "ollama")

    payload, last_error = None, None
    for _ in range(2):
        payload = _run_tune(provider, resume_text, config, model)
        try:
            _validate_tuned_rubric(str(payload.get("SCORING_RUBRIC") or ""))
            last_error = None
            break
        except ValueError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error

    payload = {k: v for k, v in payload.items() if k in _TUNE_KEYS}

    merged = dict(config)
    merged.update(payload)
    merged["TUNED"] = True
    merged["TUNED_RESUME_HASH"] = resume_fingerprint(resume_text)
    return merged


# ── Per-job resume tailoring (Apply button) ────────────────────────────────

_CUSTOMIZE_MAX_DESCRIPTION_CHARS = 6000
_MIN_CUSTOMIZED_RESUME_CHARS = 200


def _job_posting_block(job: dict[str, Any]) -> tuple[str, str, str, str, str, str]:
    title = str(job.get("title") or "").strip()
    company = str(job.get("company") or "").strip()
    location = str(job.get("location") or "").strip()
    employment_type = str(job.get("employment_type") or "").strip()
    description = str(job.get("description") or "").strip()
    if len(description) > _CUSTOMIZE_MAX_DESCRIPTION_CHARS:
        description = description[:_CUSTOMIZE_MAX_DESCRIPTION_CHARS] + "…"
    reason = str(job.get("reason") or "").strip()
    return title, company, location, employment_type, description, reason


def _qa_block(qa: list[dict[str, str]] | None) -> str:
    answered = [item for item in (qa or []) if str(item.get("answer") or "").strip()]
    if not answered:
        return ""
    lines = "\n".join(
        f"- Q: {str(item.get('question') or '').strip()}\n  A: {str(item.get('answer') or '').strip()}"
        for item in answered
    )
    return f"""

CANDIDATE'S ANSWERS TO YOUR CLARIFYING QUESTIONS (trustworthy first-person
context straight from the candidate — you may draw on these facts, but do
not embellish or extrapolate beyond what's actually stated):
{lines}
"""


def _customize_prompt(resume_text: str, job: dict[str, Any], qa: list[dict[str, str]] | None = None) -> str:
    title, company, location, employment_type, description, reason = _job_posting_block(job)

    return f"""
You are an expert resume writer tailoring a candidate's resume to one
specific job posting.

STRICT RULES — never violate these:
- Never invent, exaggerate, or imply any employer, job title, date, degree,
  certification, skill, tool, metric, or accomplishment that is not already
  present in the ORIGINAL RESUME below or in the candidate's own answers to
  your clarifying questions (if any are provided below). You may rephrase,
  reorder, re-emphasize, condense, or select a subset of the candidate's
  real, existing content to better match the posting — you may never add
  claims beyond what the candidate has actually told you.
- Keep the candidate's name, contact info, employers, job titles, and dates
  exactly as they appear in the original resume.
- Do not adopt keywords from the posting that the candidate doesn't actually
  have real experience with, even if the posting asks for them.

FORMAT — write the resume in Harvard-style paragraph format:
- Each role's experience is written as a flowing paragraph of phrases (not a
  bulleted list), each phrase starting with an action verb, describing
  experience/skills/outcomes, quantified where possible.
- Do not use personal pronouns ("I", "my"); each phrase should read as a
  phrase, not a full sentence.
- Preserve clear section headers in ALL CAPS (e.g. PROFESSIONAL EXPERIENCE,
  EDUCATION, SKILLS) and keep the same overall section structure and order
  as the original resume.
- Keep each "Organization — Title | Dates" style line on its own line so it
  stays distinguishable from the paragraph text that follows it.
- Plain text only — no markdown, no bullet characters, no bold/asterisks.

ORIGINAL RESUME:
{resume_text}

TARGET JOB POSTING:
Title: {title}
Company: {company}
Location: {location}
Employment type: {employment_type}
Description: {description}
Why this posting matched the candidate: {reason}
{_qa_block(qa)}
Rewrite the ENTIRE resume tailored to this posting, following the rules and
format above. Respond with ONLY the resume text — no preamble, no
explanation, no markdown code fences.
"""


def _customize_with_ollama(
    resume_text: str, job: dict[str, Any], model: str, qa: list[dict[str, str]] | None
) -> str:
    response = ollama.chat(
        model=model,
        messages=[{"role": "user", "content": _customize_prompt(resume_text, job, qa)}],
    )
    return response.get("message", {}).get("content", "").strip()


def _customize_with_claude(
    resume_text: str, job: dict[str, Any], model: str, api_key: str, qa: list[dict[str, str]] | None
) -> str:
    client = anthropic.Anthropic(api_key=api_key)
    request_kwargs: dict[str, Any] = {
        "model": model or "claude-opus-5",
        "max_tokens": 4096,
        "messages": [{"role": "user", "content": _customize_prompt(resume_text, job, qa)}],
    }
    if request_kwargs["model"] in ("claude-opus-5", "claude-sonnet-5"):
        request_kwargs["thinking"] = {"type": "disabled"}

    response = client.messages.create(**request_kwargs)
    if response.stop_reason == "refusal":
        raise ValueError("Claude declined to tailor the resume (safety refusal)")
    text = next(block.text for block in response.content if block.type == "text")
    return text.strip()


def _customize_with_openai_compatible(
    resume_text: str,
    job: dict[str, Any],
    model: str,
    base_url: str,
    api_key: str,
    qa: list[dict[str, str]] | None,
) -> str:
    client = openai.OpenAI(base_url=base_url, api_key=api_key or "not-needed")
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[{"role": "user", "content": _customize_prompt(resume_text, job, qa)}],
    )
    return (response.choices[0].message.content or "").strip()


def customize_resume_for_job(
    resume_text: str,
    job: dict[str, Any],
    config: dict[str, Any],
    model: str | None = None,
    qa: list[dict[str, str]] | None = None,
) -> str:
    """Asks the LLM (per config.LLM_PROVIDER) to tailor the resume to one
    specific job posting, in Harvard-style paragraph format.

    `qa` is the candidate's answers to generate_clarifying_questions(),
    below, if any -- see _qa_block for how it's folded into the prompt.

    Returns the tailored resume as plain text. The caller (ui_server.py) is
    responsible for showing the user a diff against their original resume
    before letting them download or copy it — this function does not verify
    the LLM actually followed the no-fabrication rule in the prompt.
    """
    provider = config.get("LLM_PROVIDER") or ("claude" if config.get("USE_CLAUDE") else "ollama")

    if provider == "claude":
        selected_model = model or config.get("CLAUDE_MODEL", "claude-opus-5")
        text = _customize_with_claude(
            resume_text, job, selected_model, config.get("CLAUDE_API_KEY", ""), qa
        )
    elif provider == "gemini":
        selected_model = model or config.get("GEMINI_MODEL", "gemini-3-flash")
        text = _customize_with_openai_compatible(
            resume_text, job, selected_model, GEMINI_BASE_URL, config.get("GEMINI_API_KEY", ""), qa
        )
    elif provider == "openai_compatible":
        selected_model = model or config.get("OPENAI_COMPAT_MODEL", "")
        text = _customize_with_openai_compatible(
            resume_text,
            job,
            selected_model,
            config.get("OPENAI_COMPAT_BASE_URL", "http://localhost:3001/v1"),
            config.get("OPENAI_COMPAT_API_KEY", ""),
            qa,
        )
    else:
        selected_model = model or config.get("OLLAMA_MODEL", "llama3.1")
        text = _customize_with_ollama(resume_text, job, selected_model, qa)

    if len(text) < _MIN_CUSTOMIZED_RESUME_CHARS:
        raise ValueError("Tailoring produced an implausibly short resume — try again.")
    return text


# ── Clarifying questions, asked before tailoring (Apply button) ───────────

_QUESTIONS_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "requirement": {"type": "string"},
                    "question": {"type": "string"},
                },
                "required": ["requirement", "question"],
                "additionalProperties": False,
            },
            "minItems": 0,
            "maxItems": 4,
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}

# Questions matching any of these are opinion/motivation/strategy prompts,
# not the factual fact-checks this feature is for — dropped regardless of
# what the model produces, as a backstop for prompt-following failures.
_BANNED_QUESTION_PATTERNS = (
    "resonate",
    "excite",
    "exciting",
    "passion",
    "motivat",
    "align with your",
    "align to your",
    "why do you want",
    "why this role",
    "why this company",
    "what draws you",
    "what interests you",
    "what appeals to you",
    "lead with",
    "do you think",
    "most relevant",
    "(which|what) (experience|skills).*(showcase|highlight|emphasize|relevant)",
    "how (does|would) this",
    "considering the (job|posting|role)",
)


def _questions_prompt(resume_text: str, job: dict[str, Any]) -> str:
    title, company, _location, _employment_type, description, _reason = _job_posting_block(job)

    return f"""
You are an expert resume writer about to tailor a candidate's resume for one
specific job posting. You will do the comparison between the resume and the
posting yourself — deciding what to emphasize, reorder, or reframe is your
job, not the candidate's. The ONLY reason to ask the candidate anything is
that you're missing a FACT you need in order to keep the tailored resume
truthful: a skill/tool the posting wants that isn't on the resume, an
education/certification detail, or a number/scope detail too vague to state
confidently.

CRITICAL CONSTRAINT: the candidate will answer in a plain text box and will
NEVER see the job posting, your reasoning, or any other context — only the
literal question text. So for each question, output two separate fields:

- "requirement": the specific fact, in your own plain words, that makes you
  need to ask this — e.g. "Posting requires SCORM-compliant authoring tools
  such as Articulate 360" or "Resume doesn't state degree field." Written so
  it stands alone with zero outside context.
- "question": a short, direct, answerable-in-one-line question about that
  requirement — a yes/no, a name, or a number. Never phrase it as asking the
  candidate's opinion, reaction, or strategic preference.

Ask ONLY to verify or fill in facts, such as:
- Whether the candidate has hands-on experience with a specific named
  skill/tool/technology/certification the posting wants but the resume
  doesn't mention.
- A specific education/certification detail the posting seems to care about
  that's missing, ambiguous, or incomplete on the resume.
- A specific number (years of experience, team size, budget, metric) the
  posting asks for where the resume is vague or silent.
- A specific named gap or stretch requirement — asking directly whether the
  candidate has relevant experience not currently listed.

NEVER ask the candidate to interpret, react to, or feel out the posting
("what resonates", "what excites you", "why this role"), decide strategy,
tone, or framing ("what should we lead with", "what's most relevant to
showcase") — you decide that yourself once you have the facts — or answer a
generic interview/motivation question.

Example:
{{"requirement": "Posting requires a background in Instructional Design or
Learning Experience Design.", "question": "Does your degree or a
certification cover Instructional/Learning Experience Design, or was that
self-taught/on-the-job?"}}

{{"requirement": "Posting lists Articulate 360 and SCORM as required
authoring tools; neither appears on the resume.", "question": "Have you used
Articulate 360 or built SCORM-compliant content, even if it's not listed on
your resume?"}}

Do not ask about anything the resume already answers clearly. If the resume
and posting are already detailed enough that you have no factual gaps to
verify, return an empty array — that is the common and expected case.

ORIGINAL RESUME:
{resume_text}

TARGET JOB POSTING:
Title: {title}
Company: {company}
Description: {description}

Return JSON: {{"questions": [{{"requirement": "...", "question": "..."}}]}}
"""


def _questions_with_ollama(resume_text: str, job: dict[str, Any], model: str) -> dict[str, Any]:
    response = ollama.chat(
        model=model,
        messages=[{"role": "user", "content": _questions_prompt(resume_text, job)}],
        format=_QUESTIONS_JSON_SCHEMA,
    )
    content = response.get("message", {}).get("content", "")
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        text = content
        if "```json" in text:
            text = text.split("```json", 1)[1].split("```", 1)[0]
        elif "```" in text:
            text = text.split("```", 1)[1].split("```", 1)[0]
        return json.loads(text)


def _questions_with_claude(
    resume_text: str, job: dict[str, Any], model: str, api_key: str
) -> dict[str, Any]:
    client = anthropic.Anthropic(api_key=api_key)
    request_kwargs: dict[str, Any] = {
        "model": model or "claude-opus-5",
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": _questions_prompt(resume_text, job)}],
        "output_config": {"format": {"type": "json_schema", "schema": _QUESTIONS_JSON_SCHEMA}},
    }
    if request_kwargs["model"] in ("claude-opus-5", "claude-sonnet-5"):
        request_kwargs["thinking"] = {"type": "disabled"}

    response = client.messages.create(**request_kwargs)
    if response.stop_reason == "refusal":
        raise ValueError("Claude declined to generate clarifying questions (safety refusal)")
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text)


def _questions_with_openai_compatible(
    resume_text: str, job: dict[str, Any], model: str, base_url: str, api_key: str
) -> dict[str, Any]:
    client = openai.OpenAI(base_url=base_url, api_key=api_key or "not-needed")
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[{"role": "user", "content": _questions_prompt(resume_text, job)}],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or ""
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(content[start : end + 1])


def generate_clarifying_questions(
    resume_text: str,
    job: dict[str, Any],
    config: dict[str, Any],
    model: str | None = None,
) -> list[str]:
    """Asks the LLM, acting as an expert resume writer, for a short list of
    clarifying questions worth asking before tailoring the resume to `job`
    — the same instinct a human resume writer would have before touching the
    document. Returns an empty list if the model has nothing useful to ask;
    callers should treat that (and any error) as "skip straight to
    generating," since this step is a quality nicety, not a hard gate.
    """
    provider = config.get("LLM_PROVIDER") or ("claude" if config.get("USE_CLAUDE") else "ollama")

    if provider == "claude":
        selected_model = model or config.get("CLAUDE_MODEL", "claude-opus-5")
        payload = _questions_with_claude(
            resume_text, job, selected_model, config.get("CLAUDE_API_KEY", "")
        )
    elif provider == "gemini":
        selected_model = model or config.get("GEMINI_MODEL", "gemini-3-flash")
        payload = _questions_with_openai_compatible(
            resume_text, job, selected_model, GEMINI_BASE_URL, config.get("GEMINI_API_KEY", "")
        )
    elif provider == "openai_compatible":
        selected_model = model or config.get("OPENAI_COMPAT_MODEL", "")
        payload = _questions_with_openai_compatible(
            resume_text,
            job,
            selected_model,
            config.get("OPENAI_COMPAT_BASE_URL", "http://localhost:3001/v1"),
            config.get("OPENAI_COMPAT_API_KEY", ""),
        )
    else:
        selected_model = model or config.get("OLLAMA_MODEL", "llama3.1")
        payload = _questions_with_ollama(resume_text, job, selected_model)

    return _finalize_questions(payload.get("questions", []))


def _finalize_questions(raw_questions: list[Any]) -> list[str]:
    """Turns {"requirement", "question"} pairs into self-contained question
    text, drops anything that slipped past the prompt as an opinion/strategy
    question, and caps the result at 4.
    """
    finalized: list[str] = []
    for item in raw_questions:
        if isinstance(item, dict):
            requirement = str(item.get("requirement") or "").strip()
            question = str(item.get("question") or "").strip()
            if not question:
                continue
            text = f"{requirement} {question}".strip() if requirement else question
        else:
            text = str(item).strip()
        if not text:
            continue
        lowered = text.lower()
        if any(re.search(pattern, lowered) for pattern in _BANNED_QUESTION_PATTERNS):
            continue
        finalized.append(text)
    return finalized[:4]
