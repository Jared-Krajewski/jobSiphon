"""
jobs_core.py
Contains configurations, data models, DB helpers, and all scraping functions.
"""

from __future__ import annotations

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
from datetime import date, timedelta
from typing import Any

import requests
from bs4 import BeautifulSoup
from jobspy import scrape_jobs  # type: ignore[import-untyped]
from pydantic import BaseModel, Field

_BLOCKED_COMPANY_RE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(c) for c in sorted(constants.BLOCKED_COMPANIES, key=len, reverse=True)
    )
    + r")\b"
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


# =============================================================================
# SQLITE & UTILS
# =============================================================================
def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(constants.DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seen_jobs (url TEXT PRIMARY KEY, evaluated_at TEXT)"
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


def is_us_accessible(job: Job) -> bool:
    """
    For jobs from remote-only global sources, verify they are accessible to a
    US-based candidate. Physical-location jobs from jobspy are always fine.

    Priority order:
    1. Not a remote-only source → pass (jobspy already targets US locations)
    2. Explicit global-remote signal → pass
    3. Explicit US-only signal → pass
    4. Non-US country term in location OR description → drop
    5. No country signal at all → pass (benefit of the doubt)
    """
    if job.source not in constants.REMOTE_ONLY_SOURCES:
        return True

    # Check location field first (cheapest), then first 600 chars of description
    loc_text = normalize_text(job.location)
    desc_text = normalize_text(job.description[:600])
    combined = loc_text + " " + desc_text

    # Global remote — open to all countries including US
    if any(term in combined for term in constants.GLOBAL_REMOTE_TERMS):
        return True

    # Explicitly US-only
    if any(term in combined for term in constants.US_ONLY_TERMS):
        return True

    # Non-US country mentioned in the location field → strong signal, drop
    if any(term in loc_text for term in constants.NON_US_COUNTRY_TERMS):
        logger.debug(
            f"Location filter drop (non-US location): {job.title} @ {job.company} "
            f"[{job.location}]"
        )
        return False

    # Non-US country in description AND no "remote" or US signal nearby → drop
    if any(term in desc_text for term in constants.NON_US_COUNTRY_TERMS):
        # Give benefit of doubt only if there's also a US signal nearby
        has_us_signal = any(term in combined for term in constants.US_ONLY_TERMS)
        if not has_us_signal:
            logger.debug(
                f"Location filter drop (non-US desc): {job.title} @ {job.company}"
            )
            return False

    return True


# =============================================================================
# SCRAPERS
# =============================================================================
def scrape_jobspy_combo(
    term: str, location: str, is_remote: bool
) -> list[dict[str, Any]]:
    out = []
    search_location = None if is_remote else location

    # Generate the explicit syntax string required by Google Jobs
    google_term = f"{term} jobs remote" if is_remote else f"{term} jobs near {location}"

    for site in constants.JOBSPY_SITES:
        time.sleep(random.uniform(*constants.JOBSPY_SITE_PAUSE_RANGE_SECS))
        kwargs = (
            {constants.JOBSPY_SITE_COUNTRY_KWARGS[site]: constants.JOBSPY_COUNTRY}
            if site in constants.JOBSPY_SITE_COUNTRY_KWARGS
            else {}
        )
        if site == "linkedin":
            kwargs["linkedin_fetch_description"] = False

        try:
            df = scrape_jobs(
                site_name=[site],
                search_term=term,
                google_search_term=google_term,
                location=search_location,
                is_remote=is_remote,
                results_wanted=constants.RESULTS_PER_SITE,
                **kwargs,
            )
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                out.append(
                    {
                        "title": str(row.get("title", "") or ""),
                        "company": str(row.get("company", "") or ""),
                        "url": str(row.get("job_url", "") or ""),
                        "description": str(row.get("description", "") or ""),
                        "location": str(row.get("location", "") or ""),
                        "date_posted": str(row.get("date_posted", "") or ""),
                        "employment_type": str(
                            row.get("job_type", "")
                            or row.get("employment_type", "")
                            or ""
                        ),
                        "source": str(row.get("site", site) or site),
                    }
                )
        except Exception as exc:
            logger.warning(
                f"jobspy site '{site}' combo '{term}'/'{location}' failed: {exc}"
            )
    return out


def scrape_jobspy() -> list[dict[str, Any]]:
    results = []
    combos = []
    for term in constants.SEARCH_TERMS:
        # Add physical location tasks
        for loc in constants.JOBSPY_LOCATIONS:
            combos.append((term, loc, False))
        # Add one remote-only task per search term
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


def run_scrapers_parallel() -> list[dict[str, Any]]:
    out = []
    sources = {
        "remoteok": scrape_remoteok,
        "weworkremotely": scrape_weworkremotely,
        "remotive": scrape_remotive,
        "himalayas": scrape_himalayas,
    }
    with ThreadPoolExecutor(max_workers=constants.MAX_WORKERS_SCRAPE) as pool:
        futures = {pool.submit(fn): name for name, fn in sources.items()}
        for future in as_completed(futures):
            try:
                out.extend(future.result(timeout=constants.SCRAPER_TIMEOUT_SECS))
            except Exception as exc:
                logger.warning(f"{futures[future]} failed: {exc}")

    try:
        out.extend(scrape_jobspy())
    except Exception as exc:
        logger.warning(f"jobspy failed: {exc}")
    return out
