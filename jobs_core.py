"""
jobs_core.py
Contains configurations, data models, DB helpers, and all scraping functions.
"""

from __future__ import annotations

import config_runtime
import constants
import html
import logging
import random
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import requests
from bs4 import BeautifulSoup
from jobspy import scrape_jobs  # type: ignore[import-untyped]
from jobspy.model import Country as JobspyCountry
from pydantic import BaseModel, Field

_BLOCKED_COMPANY_RE = (
    re.compile(
        r"\b(?:"
        + "|".join(
            re.escape(c) for c in sorted(constants.BLOCKED_COMPANIES, key=len, reverse=True)
        )
        + r")\b"
    )
    if constants.BLOCKED_COMPANIES
    else None
)

# =============================================================================
# LOGGING
# =============================================================================
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("job-pipeline")


# =============================================================================
# DATA MODELS
# =============================================================================
class LLMScore(BaseModel):
    score: int = Field(ge=0, le=100)
    reason: str
    summary: str


@dataclass
class Job:
    title: str
    company: str
    url: str
    description: str
    location: str
    date_posted: str
    employment_type: str
    source: str
    # ── Structured fields JobSpy already parses per-posting (see
    # scrape_jobspy_combo) instead of the pipeline re-deriving approximations
    # via regex/keyword search over raw text. Only jobspy-sourced jobs
    # populate these; every other scraper leaves them at their defaults.
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_interval: str = ""
    job_level: str = ""
    company_industry: str = ""
    skills: str = ""
    experience_range: str = ""


# =============================================================================
# SQLITE & UTILS
# =============================================================================
def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(constants.DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seen_jobs (url TEXT PRIMARY KEY, evaluated_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS job_status ("
        "url TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.commit()
    return conn


def load_seen_urls(conn: sqlite3.Connection, days: int = 7) -> set[str]:
    """
    Return URLs evaluated within the last `days` days.

    Why a window instead of all-time?
    After multiple runs the seen_jobs table accumulates every URL ever evaluated,
    including jobs that scored below the threshold. On subsequent runs those jobs
    are skipped in prefilter before the LLM ever sees them — even if the scoring
    criteria or filters have since improved. A 7-day window means:
      • Jobs seen this week are skipped (no point re-scoring unchanged postings).
      • Jobs from 8+ days ago are re-evaluated — useful when thresholds/logic change.
      • Qualified jobs reappear in apply_list after 7 days but master_list deduplicates
        by URL so they don't accumulate there.
    """
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    return {
        row[0]
        for row in conn.execute(
            "SELECT url FROM seen_jobs WHERE evaluated_at >= ?", (cutoff,)
        ).fetchall()
    }


def update_seen(conn: sqlite3.Connection, urls: list[str]) -> None:
    if not urls:
        return
    conn.executemany(
        "INSERT OR IGNORE INTO seen_jobs (url, evaluated_at) VALUES (?, ?)",
        [(url, date.today().isoformat()) for url in urls],
    )
    conn.commit()


def load_dismissed_urls(conn: sqlite3.Connection) -> set[str]:
    """URLs the user has explicitly marked "not a fit" from the UI.

    Unlike `load_seen_urls`, this has no time window -- once dismissed, a
    posting stays excluded from future runs regardless of how long ago it
    was rejected, since it's a direct correction rather than a "don't
    re-score unchanged postings" optimization.
    """
    return {
        row[0]
        for row in conn.execute(
            "SELECT url FROM job_status WHERE status = 'dismissed'"
        ).fetchall()
    }


def set_job_status(conn: sqlite3.Connection, url: str, status: str) -> None:
    conn.execute(
        "INSERT INTO job_status (url, status, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(url) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at",
        (url, status, datetime.utcnow().isoformat()),
    )
    conn.commit()


def load_job_statuses(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT url, status FROM job_status").fetchall())


def safe_get(url: str, timeout: int = 20) -> requests.Response:
    # Use the full User-Agent to avoid getting blocked by WWR
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        "Accept-Language": "en-US,en;q=0.9",
    }
    last_exc: Exception | None = None
    time.sleep(random.uniform(*constants.REQUEST_JITTER_RANGE_SECS))

    for attempt in range(1, constants.REQUEST_MAX_RETRIES + 1):
        try:
            resp = requests.get(url, timeout=timeout, headers=headers)
            if resp.status_code in {403, 408, 425, 429, 500, 502, 503, 504}:
                if attempt == constants.REQUEST_MAX_RETRIES:
                    return resp
                retry_after = resp.headers.get("Retry-After", "").strip()
                sleep_for = (
                    float(retry_after)
                    if retry_after.isdigit()
                    else constants.REQUEST_BACKOFF_BASE_SECS * attempt
                )
                time.sleep(sleep_for + random.uniform(0.1, 0.75))
                continue
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt == constants.REQUEST_MAX_RETRIES:
                raise
            time.sleep(
                constants.REQUEST_BACKOFF_BASE_SECS * attempt
                + random.uniform(0.1, 0.75)
            )
    if last_exc:
        raise last_exc
    raise RuntimeError(f"request failed for {url}")


def html_to_text(text: str) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    cleaned = html.unescape(raw)
    if "<" in cleaned and ">" in cleaned:
        cleaned = BeautifulSoup(cleaned, "lxml").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_text(text: str) -> str:
    cleaned = html_to_text(text).lower()
    for o, n in [("u.s.a", "usa"), ("u.s.", "us"), ("u.s", "us")]:
        cleaned = cleaned.replace(o, n)
    return re.sub(r"\s+", " ", re.sub(r"[,|()]+", " ", cleaned)).strip()


def join_text_bits(*parts: Any) -> str:
    return " | ".join(str(part).strip() for part in parts if str(part or "").strip())


def truncate_for_scoring(description: str, max_chars: int) -> str:
    """Keeps the head and tail of an overlong description instead of just the head.

    Knockout requirements (degree, years of experience, must-haves) are
    often listed in a "Requirements/Qualifications" section near the end
    of a posting, after an intro and responsibilities section a pure
    head-truncation would keep instead -- so a long JD could get scored
    without the LLM ever seeing the thing that should have disqualified it.
    """
    if len(description) <= max_chars:
        return description
    marker = "\n...[truncated]...\n"
    head_chars = int(max_chars * 0.7)
    tail_chars = max_chars - head_chars - len(marker)
    if tail_chars <= 0:
        return description[:max_chars]
    return description[:head_chars] + marker + description[-tail_chars:]


def _as_optional_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        result = float(value)
        return result if result > 0 else None
    except (TypeError, ValueError):
        return None


def normalize_job(item: dict[str, Any], source: str) -> Job | None:
    title = html_to_text(str(item.get("title", "") or "")).strip()
    url = str(item.get("url", "") or "").strip()
    if not title or not url:
        return None

    return Job(
        title=title,
        company=html_to_text(str(item.get("company", "") or "")).strip(),
        url=url,
        description=html_to_text(str(item.get("description", "") or "")).strip(),
        location=html_to_text(str(item.get("location", "") or "")).strip(),
        date_posted=str(item.get("date_posted", "") or "").strip(),
        employment_type=html_to_text(
            str(item.get("employment_type", "") or item.get("job_type", "") or "")
        ).strip(),
        source=source,
        salary_min=_as_optional_float(item.get("salary_min")),
        salary_max=_as_optional_float(item.get("salary_max")),
        salary_currency=str(item.get("salary_currency", "") or "").strip(),
        salary_interval=str(item.get("salary_interval", "") or "").strip(),
        job_level=html_to_text(str(item.get("job_level", "") or "")).strip(),
        company_industry=html_to_text(str(item.get("company_industry", "") or "")).strip(),
        skills=html_to_text(str(item.get("skills", "") or "")).strip(),
        experience_range=html_to_text(str(item.get("experience_range", "") or "")).strip(),
    )


# =============================================================================
# PRE-LLM QUALITY FILTERS
# =============================================================================


def passes_stack_filter(job: Job) -> bool:
    """
    Hard-drop jobs whose tech stack is clearly incompatible with the candidate's
    before they reach the LLM.

    Logic:
    - If ANY of the candidate's known stack terms appear → always pass.
      (A job that mentions React or TypeScript is worth LLM evaluation even if
      it also lists some non-matching tech.)
    - If none match, check whether the description is dominated by an
      incompatible stack (ex: Ruby/PHP/Java/.NET/etc.) and drop if so.
    """
    text = normalize_text(job.title + " " + job.description)

    # Candidate's stack is present → let it through regardless
    if any(term in text for term in constants.STACK_MATCH_TERMS):
        return True

    # Check compound incompatible stack signals (all terms in a group present)
    for signal_group in constants.INCOMPATIBLE_STACK_SIGNALS:
        if all(term in text for term in signal_group):
            logger.debug(
                f"Stack filter drop ({signal_group}): {job.title} @ {job.company}"
            )
            return False

    # Check single-term high-frequency blockers
    for term in constants.STACK_FREQUENCY_BLOCK_TERMS:
        if text.count(term) >= 3:
            logger.debug(
                f"Stack freq-filter drop ('{term}' ×{text.count(term)}): "
                f"{job.title} @ {job.company}"
            )
            return False

    return True


_COUNTRY_SYNONYM_GROUPS: dict[str, list[str]] | None = None


def _country_synonym_groups() -> dict[str, list[str]]:
    """Every jobspy-supported country's own name/synonym list, keyed by enum name.

    Built once from jobspy's own Country enum (see jobspy.model.Country) so the
    country dropdown and the country-accessibility filter below both draw from
    the same canonical list instead of a hand-maintained duplicate.
    """
    global _COUNTRY_SYNONYM_GROUPS
    if _COUNTRY_SYNONYM_GROUPS is None:
        groups = {}
        for country in JobspyCountry:
            if country.name in ("US_CANADA", "WORLDWIDE"):
                continue  # internal/pseudo entries, not real selectable countries
            names = [n.strip() for n in country.value[0].split(",") if n.strip()]
            groups[country.name] = names
        _COUNTRY_SYNONYM_GROUPS = groups
    return _COUNTRY_SYNONYM_GROUPS


def country_term_sets(country: str) -> tuple[list[str], list[str]]:
    """Returns (home_country_terms, foreign_country_terms) for a country string.

    For "usa" this returns constants.US_ONLY_TERMS / NON_US_COUNTRY_TERMS as-is
    — a hand-curated, idiom-rich list (e.g. "us-based", "authorized to work in
    the united states") kept as the default so existing US-focused searches
    don't lose quality. Any other jobspy-supported country falls back to
    plain country-name matching derived from jobspy's own Country enum.
    """
    normalized = (country or "").strip().lower()
    if normalized in ("", "usa", "us", "united states"):
        return list(constants.US_ONLY_TERMS), list(constants.NON_US_COUNTRY_TERMS)

    groups = _country_synonym_groups()
    try:
        selected = JobspyCountry.from_string(normalized)
    except ValueError:
        # Unrecognized country string -- degrade to the US term sets rather
        # than raising, since this only affects a soft relevance filter.
        return list(constants.US_ONLY_TERMS), list(constants.NON_US_COUNTRY_TERMS)

    home_terms = groups.get(selected.name, [])
    foreign_terms = [
        term for key, names in groups.items() if key != selected.name for term in names
    ]
    return home_terms, foreign_terms


# =============================================================================
# SCRAPERS
# =============================================================================
def _row_value(row: Any, key: str) -> Any:
    """Reads a pandas row cell, collapsing NaN/None to None so downstream
    code doesn't have to special-case pandas' missing-value sentinel."""
    value = row.get(key)
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def scrape_jobspy_combo(
    term: str, location: str, is_remote: bool
) -> list[dict[str, Any]]:
    out = []
    search_location = None if is_remote else location

    # Generate the explicit syntax string required by Google Jobs
    google_term = f"{term} jobs remote" if is_remote else f"{term} jobs near {location}"

    # None means "any type" (no job_type kwarg sent to JobSpy). Selecting more
    # than one type re-issues the query once per type, same as selecting more
    # search terms or locations already multiplies combos.
    job_types = constants.JOBSPY_JOB_TYPE or [None]

    for site in constants.JOBSPY_SITES:
        for job_type in job_types:
            time.sleep(random.uniform(*constants.JOBSPY_SITE_PAUSE_RANGE_SECS))
            kwargs = (
                {constants.JOBSPY_SITE_COUNTRY_KWARGS[site]: constants.JOBSPY_COUNTRY}
                if site in constants.JOBSPY_SITE_COUNTRY_KWARGS
                else {}
            )
            if site == "linkedin":
                # Fetching the real description costs one extra request per LinkedIn
                # job (slower, slightly higher block risk), but without it every
                # LinkedIn posting reaches prefilter/scoring with a blank description
                # -- meaning the stack filter, heuristic scoring, and LLM never see
                # any signal at all for an entire source.
                kwargs["linkedin_fetch_description"] = True
            if job_type:
                kwargs["job_type"] = job_type
            if constants.JOBSPY_MAX_POSTING_AGE_DAYS:
                kwargs["hours_old"] = constants.JOBSPY_MAX_POSTING_AGE_DAYS * 24

            try:
                df = scrape_jobs(
                    site_name=[site],
                    search_term=term,
                    google_search_term=google_term,
                    location=search_location,
                    is_remote=is_remote,
                    results_wanted=constants.RESULTS_PER_SITE,
                    # Normalizes hourly/monthly compensation to an annual figure
                    # (where the interval is known) so SALARY_MIN/SALARY_MAX
                    # comparisons in main.passes_salary_filter compare like units.
                    enforce_annual_salary=True,
                    **kwargs,
                )
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    row_location = str(row.get("location", "") or "")
                    # jobspy's own "location" column often stays blank or shows a
                    # physical office for remote-only combos (search_location is
                    # None here), so the UI would otherwise show no hint that the
                    # posting is remote.
                    if (is_remote or bool(row.get("is_remote"))) and "remote" not in row_location.lower():
                        row_location = join_text_bits(row_location, "Remote")
                    out.append(
                        {
                            "title": str(row.get("title", "") or ""),
                            "company": str(row.get("company", "") or ""),
                            "url": str(row.get("job_url", "") or ""),
                            "description": str(row.get("description", "") or ""),
                            "location": row_location,
                            "date_posted": str(row.get("date_posted", "") or ""),
                            "employment_type": str(
                                row.get("job_type", "")
                                or row.get("employment_type", "")
                                or ""
                            ),
                            "source": str(row.get("site", site) or site),
                            # ── Structured fields JobSpy already parses per-posting
                            # (from the ATS's own data, or regex-extracted from the
                            # description for US listings) -- see jobs_core.Job and
                            # main.passes_salary_filter / job_search_blob for how
                            # these get used downstream instead of being discarded.
                            "salary_min": _row_value(row, "min_amount"),
                            "salary_max": _row_value(row, "max_amount"),
                            "salary_currency": _row_value(row, "currency") or "",
                            "salary_interval": _row_value(row, "interval") or "",
                            "job_level": _row_value(row, "job_level") or "",
                            "company_industry": _row_value(row, "company_industry") or "",
                            "skills": _row_value(row, "skills") or "",
                            "experience_range": _row_value(row, "experience_range") or "",
                        }
                    )
            except Exception as exc:
                logger.warning(
                    f"jobspy site '{site}' combo '{term}'/'{location}' job_type '{job_type}' failed: {exc}"
                )
    return out


def scrape_jobspy() -> list[dict[str, Any]]:
    results = []
    combos = []
    for term in constants.SEARCH_TERMS:
        # Physical-location tasks, skipped entirely in remote-only mode.
        if not constants.REMOTE_ONLY:
            for loc in constants.JOBSPY_LOCATIONS:
                combos.append((term, loc, False))
        # One remote-only task per search term, if remote is wanted at all.
        if constants.INCLUDE_REMOTE or constants.REMOTE_ONLY:
            combos.append((term, None, True))

    total = len(combos)
    started_at = time.monotonic()
    logger.info(
        f"JobSpy: starting {total} (term, location) combos "
        f"across sites {constants.JOBSPY_SITES} "
        f"with {constants.MAX_WORKERS_JOBSPY} parallel workers"
    )

    completed = 0
    pool = ThreadPoolExecutor(max_workers=constants.MAX_WORKERS_JOBSPY)
    try:
        futures = {
            pool.submit(scrape_jobspy_combo, term, loc, remote): (term, loc, remote)
            for term, loc, remote in combos
        }
        pending = set(futures)
        stall_cycles = 0

        while pending:
            done, pending = wait(
                pending,
                timeout=constants.SCRAPER_TIMEOUT_SECS,
                return_when=FIRST_COMPLETED,
            )

            if not done:
                stall_cycles += 1
                logger.warning(
                    f"JobSpy: no combo has finished in the last "
                    f"{constants.SCRAPER_TIMEOUT_SECS}s "
                    f"({len(pending)} still in flight, "
                    f"{completed}/{total} done so far). "
                    f"Likely a hung request to a job board (stall {stall_cycles}/3)."
                )
                if stall_cycles >= 3:
                    logger.warning(
                        f"JobSpy: giving up on the {len(pending)} stuck combo(s) "
                        f"after {3 * constants.SCRAPER_TIMEOUT_SECS}s of no progress. "
                        f"Proceeding with {len(results)} jobs collected so far."
                    )
                    break
                continue

            stall_cycles = 0
            for future in done:
                term, loc, remote = futures[future]
                label = "remote" if remote else loc
                completed += 1
                elapsed = time.monotonic() - started_at
                avg = elapsed / completed
                remaining = (total - completed) * avg

                try:
                    combo_results = future.result()
                    results.extend(combo_results)
                    logger.info(
                        f"JobSpy [{completed}/{total}] '{term}' @ {label}: "
                        f"+{len(combo_results)} jobs (running total: {len(results)}) | "
                        f"elapsed {elapsed/60:.1f}m | est. remaining {remaining/60:.1f}m"
                    )
                except Exception as exc:
                    logger.warning(
                        f"JobSpy [{completed}/{total}] '{term}' @ {label} failed: {exc} | "
                        f"elapsed {elapsed/60:.1f}m | est. remaining {remaining/60:.1f}m"
                    )
    finally:
        # Don't block on threads stuck inside a hung HTTP call. Any leftover
        # threads become daemons-in-spirit; the process-level os._exit at the
        # end of main() ensures we don't hang at interpreter shutdown waiting
        # for them to join.
        pool.shutdown(wait=False, cancel_futures=True)

    unique_results = {job["url"]: job for job in results}.values()
    logger.info(
        f"JobSpy: done. {len(unique_results)} unique jobs from "
        f"{len(results)} total results across {completed}/{total} combos"
    )

    return list(unique_results)


def scrape_remoteok() -> list[dict[str, Any]]:
    try:
        data = safe_get("https://remoteok.com/api").json()
        return [
            {
                "title": item.get("position", ""),
                "company": item.get("company", ""),
                "url": item.get("url", ""),
                "description": join_text_bits(
                    item.get("description", ""),
                    f"Tags: {', '.join(item.get('tags', []))}",
                ),
                "location": item.get("location", "") or "Remote",
                "date_posted": str(item.get("date", "")),
                "employment_type": (
                    "Contract"
                    if "contract" in [t.lower() for t in item.get("tags", [])]
                    else ""
                ),
                "source": "remoteok",
            }
            for item in data
            if isinstance(item, dict) and "position" in item
        ]
    except Exception as exc:
        logger.warning(f"remoteok failed: {exc}")
        return []


def scrape_remotive() -> list[dict[str, Any]]:
    try:
        data = safe_get("https://remotive.com/api/remote-jobs").json().get("jobs", [])
        return [
            {
                "title": item.get("title", ""),
                "company": item.get("company_name", ""),
                "url": item.get("url", ""),
                "description": join_text_bits(
                    item.get("description", ""), f"Category: {item.get('category', '')}"
                ),
                "location": item.get("candidate_required_location", "") or "Remote",
                "date_posted": item.get("publication_date", ""),
                "employment_type": item.get("job_type", ""),
                "source": "remotive",
            }
            for item in data
        ]
    except Exception as exc:
        logger.warning(f"remotive failed: {exc}")
        return []


def scrape_himalayas() -> list[dict[str, Any]]:
    try:
        data = (
            safe_get("https://himalayas.app/jobs/api?limit=100").json().get("jobs", [])
        )
        return [
            {
                "title": item.get("title", ""),
                "company": item.get("companyName", ""),
                "url": item.get("url", "") or item.get("applicationLink", ""),
                "description": join_text_bits(
                    item.get("description", ""),
                    f"Seniority: {item.get('seniority', '')}",
                ),
                "location": join_text_bits(
                    ", ".join(
                        str(p) for p in item.get("locationRestrictions", []) or []
                    ),
                    ", ".join(
                        str(p) for p in item.get("timezoneRestrictions", []) or []
                    ),
                )
                or "Remote",
                "date_posted": item.get("publishedAt", ""),
                "employment_type": item.get("employmentType", ""),
                "source": "himalayas",
            }
            for item in data
        ]
    except Exception as exc:
        logger.warning(f"himalayas failed: {exc}")
        return []


def scrape_weworkremotely() -> list[dict[str, Any]]:
    jobs = []
    for feed_url in constants.WWR_RSS_FEEDS:
        try:
            resp = safe_get(feed_url)
            body = (resp.text or "").strip()
            if resp.status_code != 200 or not body:
                logger.warning(
                    f"weworkremotely feed {feed_url} returned "
                    f"status={resp.status_code}, body_len={len(body)}; skipping"
                )
                continue
            root = ET.fromstring(body)
            for item in root.findall("./channel/item"):
                raw_title = html_to_text(item.findtext("title", default=""))
                maybe_comp, sep, maybe_title = raw_title.partition(":")
                title = maybe_title.strip() if sep else raw_title
                company = maybe_comp.strip() if sep else ""
                link = (
                    item.findtext("link", default="")
                    or item.findtext("guid", default="")
                    or ""
                ).strip()
                if link:
                    jobs.append(
                        {
                            "title": title,
                            "company": company,
                            "url": link,
                            "description": item.findtext("description", default=""),
                            "location": join_text_bits(
                                item.findtext("region", ""),
                                item.findtext("country", ""),
                            ),
                            "date_posted": item.findtext("pubDate", ""),
                            "employment_type": item.findtext("type", ""),
                            "source": "weworkremotely",
                        }
                    )
        except Exception as exc:
            logger.warning(f"weworkremotely feed {feed_url} failed: {exc}")
    return jobs


def _lever_created_at_to_iso(epoch_ms: Any) -> str:
    try:
        return datetime.utcfromtimestamp(int(epoch_ms) / 1000).date().isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def scrape_greenhouse_board(token: str) -> list[dict[str, Any]]:
    try:
        resp = safe_get(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        )
        if resp.status_code == 404:
            # Company isn't on Greenhouse under this token (migrated ATS, or the
            # slug guess was wrong) -- not an error, just nothing to contribute.
            return []
        resp.raise_for_status()
        jobs = resp.json().get("jobs", [])
        return [
            {
                "title": item.get("title", ""),
                "company": item.get("company_name", "") or token,
                "url": item.get("absolute_url", ""),
                "description": item.get("content", ""),
                "location": (item.get("location") or {}).get("name", ""),
                "date_posted": item.get("first_published", "")
                or item.get("updated_at", ""),
                "employment_type": "",
                "source": "greenhouse",
            }
            for item in jobs
        ]
    except Exception as exc:
        logger.warning(f"greenhouse board '{token}' failed: {exc}")
        return []


def scrape_lever_board(token: str) -> list[dict[str, Any]]:
    try:
        resp = safe_get(f"https://api.lever.co/v0/postings/{token}?mode=json")
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        out = []
        for item in resp.json():
            categories = item.get("categories") or {}
            location = str(categories.get("location", "") or item.get("country", ""))
            if item.get("workplaceType") == "remote" and "remote" not in location.lower():
                location = join_text_bits(location, "Remote")
            out.append(
                {
                    "title": item.get("text", ""),
                    "company": token,
                    "url": item.get("hostedUrl", ""),
                    "description": join_text_bits(
                        item.get("descriptionPlain", ""),
                        item.get("additionalPlain", ""),
                    ),
                    "location": location,
                    "date_posted": _lever_created_at_to_iso(item.get("createdAt")),
                    "employment_type": categories.get("commitment", ""),
                    "source": "lever",
                }
            )
        return out
    except Exception as exc:
        logger.warning(f"lever board '{token}' failed: {exc}")
        return []


def scrape_greenhouse() -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=constants.MAX_WORKERS_SCRAPE) as pool:
        futures = {
            pool.submit(scrape_greenhouse_board, token): token
            for token in constants.TARGET_COMPANY_BOARD_TOKENS
        }
        for future in as_completed(futures):
            jobs.extend(future.result())
    return jobs


def scrape_lever() -> list[dict[str, Any]]:
    # Same token list as scrape_greenhouse -- there's no reliable way to know
    # upfront which ATS a given target company uses, so every token is tried
    # against both APIs. A wrong guess is just a harmless 404 (see
    # scrape_greenhouse_board / scrape_lever_board).
    jobs: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=constants.MAX_WORKERS_SCRAPE) as pool:
        futures = {
            pool.submit(scrape_lever_board, token): token
            for token in constants.TARGET_COMPANY_BOARD_TOKENS
        }
        for future in as_completed(futures):
            jobs.extend(future.result())
    return jobs


def run_scrapers_parallel() -> list[dict[str, Any]]:
    out = []
    # Direct-from-ATS boards for named target employers -- run regardless of
    # remote preference since they list every open role at that company, not
    # just remote ones (is_target_location filters onsite/foreign roles same
    # as any other source).
    sources = {
        "greenhouse": scrape_greenhouse,
        "lever": scrape_lever,
    }
    # These boards are 100% remote listings -- pointless to scrape if the
    # candidate doesn't want remote roles at all.
    if constants.INCLUDE_REMOTE or constants.REMOTE_ONLY:
        sources.update(
            {
                "remoteok": scrape_remoteok,
                "weworkremotely": scrape_weworkremotely,
                "remotive": scrape_remotive,
                "himalayas": scrape_himalayas,
            }
        )
    if sources:
        with ThreadPoolExecutor(max_workers=constants.MAX_WORKERS_SCRAPE) as pool:
            futures = {pool.submit(fn): name for name, fn in sources.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    out.extend(future.result(timeout=constants.SCRAPER_TIMEOUT_SECS))
                except Exception as exc:
                    logger.warning(f"{name} failed: {exc}")
                config_runtime.write_progress(
                    None,
                    stage="scraping",
                    message=f"Scraped {name} — {len(out)} jobs found so far",
                    scraped_count=len(out),
                )

    try:
        out.extend(scrape_jobspy())
    except Exception as exc:
        logger.warning(f"jobspy failed: {exc}")
    config_runtime.write_progress(
        None,
        stage="scraping",
        message=f"Scraping done — {len(out)} raw job postings found",
        scraped_count=len(out),
    )
    return out
