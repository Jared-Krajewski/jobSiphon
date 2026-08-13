"""
main.py
Pipeline orchestration, filtering, LLM evaluation, file writing, and expiration checks.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from typing import Any

import constants
import ollama
import requests
from pydantic import ValidationError

import config_runtime

config_runtime.load_runtime_config()

from jobs_core import (
    _BLOCKED_COMPANY_RE,
    Job,
    LLMScore,
    init_db,
    load_seen_urls,
    logger,
    normalize_job,
    normalize_text,
    passes_stack_filter,
    run_scrapers_parallel,
    update_seen,
)


# =============================================================================
# VALIDATION & CLEANUP
# =============================================================================
def is_job_active(row: dict[str, Any]) -> dict[str, Any] | None:
    """Checks if a URL returns a 404/410 or explicitly states the job is closed."""
    url = row.get("url")
    if not url:
        return None

    try:
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
        resp = requests.get(url, headers=headers, timeout=10, allow_redirects=True)

        if resp.status_code in {404, 410}:
            return None

        text = resp.text.lower()
        closed_phrases = [
            "this job is no longer available",
            "position closed",
            "job has expired",
            "position has been filled",
            "we can't find this page",
            "we can’t find this page",
            "isn't available right now",
            "isn’t available right now",
        ]
        if any(p in text for p in closed_phrases):
            return None

        return row
    except requests.RequestException:
        # Keep row if request fails to avoid false positive removals
        return row


def verify_active_jobs(csv_path: str, md_path: str, title: str, desc: str) -> None:
    """Cleans out expired and stale jobs from existing output lists concurrently."""
    if not os.path.exists(csv_path):
        return

    with open(csv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        return

    # ── Drop anything past MASTER_LIST_MAX_AGE_DAYS first. Many ATS pages
    # keep returning 200 for closed postings, so the live-check below won't
    # catch everything; age is a reliable backstop.
    cutoff = date.today() - timedelta(days=constants.MASTER_LIST_MAX_AGE_DAYS)
    fresh_rows = []
    stale_count = 0
    for row in rows:
        found = row.get("date_found", "")
        try:
            if found and datetime.strptime(found, "%Y-%m-%d").date() < cutoff:
                stale_count += 1
                continue
        except ValueError:
            pass  # unparseable date - keep it, let the live-check decide
        fresh_rows.append(row)

    if stale_count:
        logger.info(
            f"Pruned {stale_count} master list entries older than "
            f"{constants.MASTER_LIST_MAX_AGE_DAYS} days"
        )

    if not fresh_rows:
        write_lists([], csv_path, md_path, title, desc)
        return

    logger.info(f"Verifying {len(fresh_rows)} jobs in {csv_path} for expiration...")
    active_rows = []
    checked = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(is_job_active, row): row for row in fresh_rows}
        for future in as_completed(futures):
            checked += 1
            res = future.result()
            if res:
                active_rows.append(res)
            if checked % 25 == 0 or checked == len(fresh_rows):
                logger.info(
                    f"Verification progress: {checked}/{len(fresh_rows)} checked, "
                    f"{len(active_rows)} still active"
                )

    removed = len(rows) - len(active_rows)
    if removed > 0 or stale_count:
        logger.info(
            f"Removed {len(rows) - len(active_rows) - stale_count} expired "
            f"and {stale_count} stale jobs from {csv_path} "
            f"({len(active_rows)} remaining)"
        )
        active_rows.sort(key=lambda r: int(r.get("score", 0)), reverse=True)
        write_lists(active_rows, csv_path, md_path, title, desc)


def write_lists(
    rows: list[dict[str, Any]], csv_path: str, md_path: str, title: str, desc: str
) -> None:
    """Utility to write output lists in standard formats."""
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n{desc}\n\n")
        if not rows:
            f.write("No active jobs currently tracked.\n")
        else:
            for r in rows:
                loc = f" | {r.get('location')}" if r.get("location") else ""
                emp = (
                    f" | {r.get('employment_type')}" if r.get("employment_type") else ""
                )
                header = f"**{r.get('title', 'Untitled')}** \u2014 {r.get('company', 'Unknown')}{loc}{emp}"
                snippet = r.get("description", "").strip()
                snippet = (snippet[:160] + "\u2026") if len(snippet) > 160 else snippet
                reason = " ".join(str(r.get("reason", "")).split())
                reason = (reason[:220] + "\u2026") if len(reason) > 220 else reason

                f.write(f"- {header}  \n  [{r['source']}]({r['url']})\n")
                if snippet:
                    f.write(f"  _{snippet}_  \n")
                if r.get("fit_signals"):
                    f.write(f"  Fit signals: {r['fit_signals']}  \n")
                if reason:
                    f.write(f"  Why it fits: {reason}\n")
                f.write("\n")

    if rows:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            # Safely aggregate all possible keys to prevent missing-field errors
            fieldnames = list(dict.fromkeys(k for row in rows for k in row))
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)


# =============================================================================
# FILTERING & HEURISTICS
# =============================================================================
def is_blocked_title(title: str) -> bool:
    title_l = title.lower()
    # Exception list overrides blocked terms — TAM, TPM, etc. contain "manager"
    # but are explicitly target IC roles.
    if any(t in title_l for t in constants.BLOCKED_TITLE_EXCEPTIONS):
        return False
    if (
        any(t in title_l for t in constants.BLOCKED_TITLE_TERMS)
        or constants.BLOCKED_LEVEL_RE.search(title)
        or constants.SR_TITLE_BLOCKED_RE.search(title_l)
    ):
        return True
    return False


def is_blocked_company(company: str) -> bool:
    return bool(_BLOCKED_COMPANY_RE.search(company.lower().strip()))


def is_target_location(job: Job) -> bool:
    location_text = normalize_text(job.location)
    desc_text = normalize_text(job.description[:1500])
    combined = f"{location_text} {desc_text}".strip()

    # ── Hard drop: explicit non-US country in the location field ─────────────
    # This MUST come before any "remote" pass-through, otherwise "Remote (UK)"
    # or "Remote, Europe" jobs sneak through on the \bremote\b pattern.
    if any(t in f" {location_text} " for t in constants.NON_US_COUNTRY_TERMS):
        return False

    # ── Physical match: remote-first nationwide search, no city anchoring ────
    # (Previously hard-matched Portland/Seattle; candidate now targets remote
    # roles anywhere in the US, so location fit is decided entirely by the
    # remote-detection logic below.)
    if constants.TARGET_LOCATION_PATTERNS[0].search(location_text):  # remote
        return True

    is_remote_src = job.source in constants.REMOTE_ONLY_SOURCES
    has_us_only = any(t in normalize_text(combined) for t in constants.US_ONLY_TERMS)
    has_global = any(t in combined for t in constants.GLOBAL_REMOTE_TERMS)
    has_remote_kw = any(t in combined for t in constants.REMOTE_MODE_TERMS)

    # ── JobSpy (indeed, google, linkedin): already US geo-targeted ───────────
    # Don't require explicit "US only" language — these scrapers were given
    # Portland/Seattle or is_remote=True with USA country codes. Just confirm
    # there's a remote/hybrid/WFH signal somewhere in the posting.
    if not is_remote_src:
        return has_remote_kw

    # ── Global remote sources (remoteok, remotive, himalayas, wwr) ───────────
    # Explicit US targeting → eligible
    if has_us_only:
        return True

    # Worldwide/global → US candidates are accepted → pass
    if has_global:
        return True

    # Non-US country anywhere in the description (without a US counter-signal)
    if any(t in desc_text for t in constants.NON_US_COUNTRY_TERMS):
        return False

    # Has a remote keyword and no exclusion signals → benefit of the doubt
    return has_remote_kw


def job_search_blob(job: Job) -> str:
    return normalize_text(
        " ".join(
            p
            for p in [
                job.title,
                job.company,
                job.location,
                job.employment_type,
                job.description[:2000],
            ]
            if p
        )
    )


def role_signal_score(job: Job) -> int:
    # Replace hyphens with spaces so "Full-Stack Engineer" matches "full stack engineer",
    # "Part-Time Developer" doesn't break matching, etc.
    title_l = normalize_text(job.title).replace("-", " ")
    blob_l = job_search_blob(job)
    score = sum(1 for t in constants.DIRECT_ROLE_TITLE_TERMS if t in title_l) * 8
    soft_hits = sum(1 for t in constants.SOFT_ROLE_TITLE_TERMS if t in title_l)
    tech_hits = sum(1 for t in constants.TECH_CONTEXT_TERMS if t in blob_l)

    if soft_hits and tech_hits:
        score += min(soft_hits, 2) * 3
    if sum(1 for t in constants.PEOPLE_FORWARD_TERMS if t in blob_l) and tech_hits:
        score += 2
    return score


def heuristic_fit_adjustment(job: Job) -> tuple[int, list[str]]:
    blob = job_search_blob(job)
    adj, signals = 0, []

    rs = role_signal_score(job)
    if rs >= 16:
        adj += 10
        signals.append("target role family")
    elif rs >= 8:
        adj += 6
        signals.append("adjacent technical/client-facing role")

    if any(t in blob for t in constants.PEOPLE_FORWARD_TERMS):
        adj += 6
        signals.append("client-facing / cross-functional")
    if any(t in blob for t in constants.STARTUP_SIGNAL_TERMS):
        adj += 5
        signals.append("startup / small-team")
    if any(t in blob for t in constants.SAAS_EDTECH_SIGNAL_TERMS):
        adj += 5
        signals.append("SaaS / EdTech domain")
    if any(t in blob for t in constants.PROGRAM_BUILDER_SIGNAL_TERMS):
        adj += 5
        signals.append("0-to-1 program builder fit")

    company_l = normalize_text(job.company)
    if any(t in company_l for t in constants.TARGET_EMPLOYER_TERMS):
        adj += 6
        signals.append("target employer")

    if any(t in job.employment_type.lower() for t in constants.CONTRACT_TERMS) or any(
        t in blob for t in constants.CONTRACT_TERMS
    ):
        adj += 3
        signals.append("contract / consulting-friendly")

    if constants.PREFERRED_EXPERIENCE_RE.search(normalize_text(job.description)):
        adj += 4
        signals.append("5-15 yrs experience range match")

    return adj, list(dict.fromkeys(signals))


def prefilter(jobs: list[Job], seen_urls: set[str]) -> list[Job]:
    kept, company_counts = [], {}
    counts = {
        "seen": 0,
        "blocked_title": 0,
        "low_signal": 0,
        "error_page": 0,
        "location": 0,
        "no_desc": 0,
        "experience": 0,
        "blocked_company": 0,
        "stack": 0,
        "company_cap": 0,
    }

    for job in jobs:
        if job.url in seen_urls:
            counts["seen"] += 1
            continue
        if is_blocked_title(job.title):
            counts["blocked_title"] += 1
            continue
        if role_signal_score(job) < 4:
            counts["low_signal"] += 1
            continue

        desc_lower = job.description.lower()
        if any(
            phrase in desc_lower
            for phrase in [
                "we can't find this page",
                "we can’t find this page",
                "isn't available right now",
                "isn’t available right now",
            ]
        ):
            counts["error_page"] += 1
            continue
        if not is_target_location(job):
            counts["location"] += 1
            continue
        if (
            not job.description
            and job.source not in constants.DESCRIPTION_OPTIONAL_SOURCES
        ):
            counts["no_desc"] += 1
            continue
        if constants.EXPERIENCE_HARD_BLOCK_RE.search(job.description):
            counts["experience"] += 1
            continue
        if is_blocked_company(job.company):
            counts["blocked_company"] += 1
            continue
        if not passes_stack_filter(job):
            counts["stack"] += 1
            continue

        ckey = job.company.lower().strip()
        if company_counts.get(ckey, 0) >= constants.MAX_PER_COMPANY:
            counts["company_cap"] += 1
            continue

        company_counts[ckey] = company_counts.get(ckey, 0) + 1
        kept.append(job)

    total_in = len(jobs)
    logger.info(
        f"Prefilter: {total_in} in → {len(kept)} kept  |  "
        f"seen={counts['seen']}  title={counts['blocked_title']}  "
        f"signal={counts['low_signal']}  location={counts['location']}  "
        f"experience={counts['experience']}  company={counts['blocked_company']}  "
        f"stack={counts['stack']}  cap={counts['company_cap']}"
    )
    return kept


def rank_for_scoring(jobs: list[Job], resume_skills: list[str]) -> list[Job]:
    pts = list(
        dict.fromkeys(
            [
                "software engineer",
                "frontend",
                "full stack",
                "react",
                "typescript",
                "node",
                "python",
                "implementation",
                "integration",
                "solutions",
                "support engineer",
                "technical support",
                "technical consultant",
                "deployment",
                "client-facing",
                "customer-facing",
                "healthcare",
                "medtech",
                "startup",
                "iot",
                "embedded",
                "mqtt",
                "field service",
                "clinical",
                "paramedic",
                "ems",
                "technical writer",
                "qa engineer",
                "test automation",
                "sdet",
                "devops",
                "site reliability",
                "sre",
                "it support",
                "help desk",
            ]
            + resume_skills
        )
    )

    def score_job(job: Job):
        title_l, blob_l = normalize_text(job.title), job_search_blob(job)
        return (
            role_signal_score(job)
            + heuristic_fit_adjustment(job)[0]
            + sum(1 for t in pts if t in title_l),
            sum(1 for t in pts if t in blob_l),
        )

    return sorted(jobs, key=score_job, reverse=True)


# =============================================================================
# RESUME & LLM
# =============================================================================
def read_resume() -> str:
    """Loads the single resume file. Falls back to a hardcoded default if missing."""
    # NOTE: uses the first configured resume path. If constants.py still has
    # RESUME_PATHS as a list (resume.txt, resume2.txt, resume3.txt), only the
    # first one is read now — the others are unused. this just reads
    # RESUME_PATHS[0] so no constants.py edit is required.
    path = constants.RESUME_PATHS[0]
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            if text := f.read().strip():
                return text
    return (
        "Customer Education, Learning Experience & Curriculum leader with 12+ years of experience "
        "in customer education, customer success, and customer support leadership at B2B SaaS "
        "companies. Owns Front Academy end-to-end (curriculum design, LMS administration, "
        "video-based learning, onboarding/adoption enablement, generative AI-assisted content "
        "production). BS Graphic Communications, Cal Poly San Luis Obispo."
    )


def parse_resume_skills(text: str) -> list[str]:
    skills, lines = [], text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().upper() == "SKILLS")
    except StopIteration:
        return skills
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if (
            re.match(r"^[A-Z]{2,}(?:\s+[A-Z]+)*$", stripped)
            and ":" not in stripped
            and len(stripped) < 30
        ):
            break
        if ":" in stripped:
            for item in stripped.partition(":")[2].split(","):
                token = re.sub(r"[^a-z0-9.#+\-/ ]", "", item.strip().lower()).strip()
                if 2 <= len(token) <= 30:
                    skills.append(token)
    return skills


def score_with_ollama(resume_text: str, job: Job) -> LLMScore:
    max_chars = constants.SCORING_DESCRIPTION_MAX_CHARS
    prompt = constants.SCORING_PROMPT_TEMPLATE.format(
        title=job.title,
        company=job.company,
        location=job.location,
        employment_type=job.employment_type or "Unknown",
        description=job.description[:max_chars],
    )

    resp = ollama.chat(
        model=constants.OLLAMA_MODEL,
        options={"temperature": 0, "num_ctx": 8192},
        messages=[
            {
                "role": "system",
                "content": constants.SCORING_SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        format={
            "type": "object",
            "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
            "required": ["score", "reason"],
        },
    )

    content = resp["message"]["content"]
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise ValueError(f"Invalid JSON: {content[:200]}")
        payload = json.loads(content[start : end + 1])
    return LLMScore.model_validate(payload)


def evaluate_batch(jobs: list[Job], resume_text: str) -> list[dict[str, Any]]:
    evaluated, started_at = [], time.monotonic()
    total = len(jobs)
    qualified_count = 0

    logger.info(
        f"Scoring phase: {total} jobs queued "
        f"(time budget: {constants.MAX_SCORING_SECONDS / 3600:.1f}h, "
        f"min match score: {constants.MIN_MATCH_SCORE})"
    )

    with open(constants.APPLY_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=constants.CSV_FIELDS)
        writer.writeheader()

    for idx, job in enumerate(jobs, start=1):
        elapsed = time.monotonic() - started_at
        if elapsed >= constants.MAX_SCORING_SECONDS:
            logger.info(
                f"Scoring phase: time budget reached after {idx - 1}/{total} jobs "
                f"({qualified_count} qualifying)"
            )
            break

        try:
            score = score_with_ollama(resume_text, job)
            adj, signals = heuristic_fit_adjustment(job)
            final_score = max(0, min(100, score.score + adj))
            row = {
                "title": job.title,
                "company": job.company,
                "location": job.location,
                "employment_type": job.employment_type,
                "url": job.url,
                "source": job.source,
                "date_found": date.today().isoformat(),
                "llm_score": score.score,
                "score": final_score,
                "fit_signals": ", ".join(signals[:4]),
                "reason": " ".join(score.reason.split()),
                "description": job.description[:200].strip(),
            }
            evaluated.append(row)

            if final_score >= constants.MIN_MATCH_SCORE:
                qualified_count += 1
                with open(
                    constants.APPLY_CSV_PATH, "a", newline="", encoding="utf-8"
                ) as f:
                    csv.DictWriter(f, fieldnames=constants.CSV_FIELDS).writerow(row)
                logger.info(
                    f"  -> QUALIFIED ({final_score}): {job.title} @ {job.company}"
                )
        except Exception as exc:
            logger.warning(f"scoring failed for {job.url}: {exc}")

        # Periodic progress summary with ETA
        if idx % 10 == 0 or idx == total:
            elapsed = time.monotonic() - started_at
            avg_per_job = elapsed / idx
            remaining = (total - idx) * avg_per_job
            logger.info(
                f"Scoring progress: {idx}/{total} jobs scored "
                f"({qualified_count} qualifying so far) | "
                f"elapsed {elapsed / 60:.1f}m | "
                f"avg {avg_per_job:.1f}s/job | "
                f"est. remaining {remaining / 60:.1f}m"
            )

    logger.info(
        f"Scoring phase complete: {len(evaluated)}/{total} jobs scored, "
        f"{qualified_count} qualifying"
    )
    return evaluated


# =============================================================================
# PIPELINE EXECUTION
# =============================================================================
def main():
    # ── 1. Add argument parsing ──
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--score-only", action="store_true", help="Skip scraping and score cached jobs"
    )
    args = parser.parse_args()

    logger.info("Starting job discovery pipeline")
    conn = init_db()

    try:
        # Pre-pipeline cleanup
        verify_active_jobs(
            constants.MASTER_CSV_PATH,
            constants.MASTER_MD_PATH,
            "Master Apply List",
            "_Cumulative list of all active jobs._",
        )

        seen_urls = load_seen_urls(conn)
        CACHE_PATH = "scraped_jobs_cache.json"

        # ── 2. Handle the routing ──
        if args.score_only:
            logger.info("Loading cached jobs from disk to skip scraping...")
            if not os.path.exists(CACHE_PATH):
                logger.error("Cache file not found. You must run a full scrape first.")
                return
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                raw_jobs = json.load(f)
        else:
            # 1. Scrape
            raw_jobs = run_scrapers_parallel()

            # Cache the results immediately in case of downstream failure
            with open(CACHE_PATH, "w", encoding="utf-8") as f:
                json.dump(raw_jobs, f)
            logger.info(f"Cached {len(raw_jobs)} raw jobs to {CACHE_PATH}")

        # 2. Dedupe
        deduped = {}
        for item in raw_jobs:
            if n := normalize_job(item, item.get("source", "unknown")):
                deduped[n.url] = n

        # ... The rest of your main() remains exactly the same ...

        # 3. Filter
        filtered = prefilter(list(deduped.values()), seen_urls)

        # 4. Rank
        resume_text = read_resume()
        skills = parse_resume_skills(resume_text)
        to_score = rank_for_scoring(filtered, skills)[: constants.MAX_JOBS_TO_SCORE]

        # 5. Score
        evaluated = evaluate_batch(to_score, resume_text)
        qualified = sorted(
            [r for r in evaluated if int(r["score"]) >= constants.MIN_MATCH_SCORE],
            key=lambda x: int(x["score"]),
            reverse=True,
        )

        # 6. Write Outputs
        if qualified:
            # Re-read applying jobs to merge
            if os.path.exists(constants.MASTER_CSV_PATH):
                with open(constants.MASTER_CSV_PATH, "r", encoding="utf-8") as f:
                    master_rows = list(csv.DictReader(f))
            else:
                master_rows = []

            master_rows.extend(qualified)
            master_rows = sorted(
                {r["url"]: r for r in master_rows}.values(),
                key=lambda x: int(x.get("score", 0)),
                reverse=True,
            )

            write_lists(
                qualified,
                constants.APPLY_CSV_PATH,
                constants.APPLY_MD_PATH,
                f"Apply List - {date.today().isoformat()}",
                "_Generated current run._",
            )
            write_lists(
                master_rows,
                constants.MASTER_CSV_PATH,
                constants.MASTER_MD_PATH,
                "Master Apply List",
                "_Cumulative list of all qualifying jobs._",
            )

        update_seen(conn, [j["url"] for j in evaluated if j.get("url")])
        logger.info("Pipeline complete")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
