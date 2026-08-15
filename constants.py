import re

OLLAMA_MODEL = "llama3.1"

# ── Scoring/tuning backend. One of "ollama" | "claude" | "gemini" |
# "openai_compatible". Selects which of the functions below
# (score_with_ollama / score_with_claude / score_with_gemini /
# score_with_openai_compatible in main.py) handles both job scoring and
# "tune from resume". All API keys/URLs are per-client (see
# config_runtime.py) and never written to constants.py itself.
LLM_PROVIDER = "ollama"

# USE_CLAUDE is kept in sync with LLM_PROVIDER == "claude" by
# config_runtime.save_config for backward compatibility with any code or
# saved config.json still reading the old boolean directly.
USE_CLAUDE = False
CLAUDE_API_KEY = ""
CLAUDE_MODEL = "claude-opus-5"

# ── Gemini backend (LLM_PROVIDER == "gemini"), talked to via Google's
# OpenAI-compatible endpoint (see GEMINI_BASE_URL in main.py). Gemini 3 Flash
# has the most generous free tier as of this writing, so it's the default --
# GEMINI_MODEL is free text in the UI so any other Gemini model name works too.
# GEMINI_API_KEY falls back to the GEMINI_API_KEY variable in a .env file at
# the repo root (see config_runtime.py) if not set per-client.
GEMINI_API_KEY = ""
GEMINI_MODEL = "gemini-3-flash"

# ── Generic OpenAI-compatible backend (LLM_PROVIDER == "openai_compatible").
# Works with any server exposing an OpenAI-style /v1 chat completions API:
# a self-hosted FreeLLMAPI router (https://github.com/tashfeenahmed/freellmapi,
# default http://localhost:3001/v1), LM Studio, vLLM, llama.cpp, etc.
OPENAI_COMPAT_BASE_URL = "http://localhost:3001/v1"
OPENAI_COMPAT_API_KEY = ""
OPENAI_COMPAT_MODEL = ""

# ── Minimum score (0-100) a job must receive from the LLM to appear in output
# Set to 50 to align with the LLM rubric: 50-69 = "Marginal fit, not disqualifying".
# The heuristic adjustment on top means a raw-50 job often ends up 60-70 in the
# final score, so this threshold doesn't let junk through — it just stops
# cutting off genuinely viable borderline matches.
MIN_MATCH_SCORE = 50

# ── Band below MIN_MATCH_SCORE that still gets surfaced as a lower-confidence
# "maybe" tier instead of being silently dropped. LLM scores are noisy near
# the cutoff, so a 45 and a 50 aren't meaningfully different -- showing the
# near-misses (tagged as such) instead of discarding them recovers borderline
# fits without lowering the bar for what counts as a real match.
MAYBE_MATCH_SCORE_DELTA = 15

CSV_FIELDS = [
    "score",
    "tier",
    "llm_score",
    "title",
    "company",
    "location",
    "employment_type",
    "source",
    "date_found",
    "fit_signals",
    "reason",
    "summary",
    "salary_min",
    "salary_max",
    "salary_currency",
    "url",
    "description",
]

# ── Job title search terms sent to every scraper ──────────────────────────
# Individual-contributor / senior-IC roles across Customer Education, L&D,
# Curriculum & Instructional Design, LXD, Customer Success, CX, and Support.
# Cast wide on purpose — candidate has 12+ years spanning all of these.
SEARCH_TERMS = [
    "Customer Education Manager",
    "Senior Customer Education Manager",
    "Customer Education Specialist",
    "Customer Education Lead",
    "Customer Education Program Manager",
    "Learning Experience Designer",
    "Senior Learning Experience Designer",
    "Learning Experience Manager",
    "LXD Designer",
    "Curriculum Designer",
    "Senior Curriculum Designer",
    "Curriculum Manager",
    "Curriculum Development Manager",
    "Instructional Designer",
    "Senior Instructional Designer",
    "Instructional Systems Designer",
    "Learning & Development Manager",
    "L&D Manager",
    "L&D Program Manager",
    "Training Manager",
    "Training Specialist",
    "Training Program Manager",
    "Customer Training Manager",
    "Customer Training Specialist",
    "Customer Enablement Manager",
    "Customer Enablement Specialist",
    "Product Education Manager",
    "Product Education Specialist",
    "Technical Curriculum Developer",
    "Onboarding Program Manager",
    "Customer Onboarding Manager",
    "Customer Success Manager",
    "Senior Customer Success Manager",
    "Strategic Customer Success Manager",
    "Customer Success Lead",
    "Customer Success Operations Manager",
    "Customer Success Enablement Manager",
    "Customer Experience Manager",
    "Customer Support Manager",
    "Support Enablement Manager",
    "Support Training Manager",
    "Knowledge Management Manager",
    "Knowledge Base Manager",
    "LMS Administrator",
    "Learning Systems Manager",
    "Education Program Manager",
    "Academy Program Manager",
    "Technical Writer",
    "Documentation Manager",
    "E-Learning Developer",
    "E-Learning Specialist",
    "Enablement Manager",
    "Sales Enablement Manager",
    "Partner Enablement Manager",
    "Customer Advocacy Manager",
    "Community & Education Manager",
    "Customer Community Manager",
    "Content Strategist",
]

# ── Target cities/regions for on-site or hybrid roles. Empty means no
# physical-location search — see INCLUDE_REMOTE / REMOTE_ONLY below.
JOBSPY_LOCATIONS: list[str] = []

# ── Whether to search remote roles at all, and whether to search ONLY remote
# roles (skipping JOBSPY_LOCATIONS city combos entirely). Candidate is
# remote-first with no city anchoring, so both default on.
INCLUDE_REMOTE = True
REMOTE_ONLY = True

# ── Results requested from each job board per (search term, location) combo
# Raised from 50 → 100. Running unattended overnight, so favor coverage.
RESULTS_PER_SITE = 100

# ── Scraper request rate (requests per second)
REQUESTS_PER_SECOND = 0.4

# ── Job board sites used by jobspy ────────────────────────────────────────
# zip_recruiter intentionally excluded: JobSpy's ZipRecruiter scraper is
# reliably blocked by Cloudflare's WAF (403 forbidden / "forbidden cf-waf"),
# a known unresolved upstream issue. It returns zero results
# and just adds failed requests, so it's not worth the combo overhead.
JOBSPY_SITES = ["indeed", "google", "linkedin"]
JOBSPY_COUNTRY = "USA"

# ── Optional JobSpy fetch filters, all off (no-op) by default so existing
# runs behave exactly as before. Set from the UI/config; see
# jobs_core.scrape_jobspy_combo for how each is applied.
# Subset of "fulltime" | "parttime" | "contract" | "internship". Empty means
# any type. Selecting more than one re-runs each site query once per type.
JOBSPY_JOB_TYPE = []
# 0 disables the filter. Otherwise only postings JobSpy reports as posted
# within this many days are kept -- cuts stale listings before they ever
# reach prefilter/LLM scoring, instead of relying solely on the post-hoc
# is_job_active() link check in main.py.
JOBSPY_MAX_POSTING_AGE_DAYS = 0

# ── Optional salary floor/ceiling (annual, candidate's local currency). 0
# means unset. A posting is only dropped when its OWN salary range is known
# and provably doesn't overlap this range -- postings with no salary data
# always pass, since most listings don't disclose one. See
# main.passes_salary_filter.
SALARY_MIN = 0
SALARY_MAX = 0
JOBSPY_SITE_COUNTRY_KWARGS = {
    "indeed": "country_indeed",
    "linkedin": "country_linkedin",
    "zip_recruiter": "country_zip_recruiter",
}

# ── Per-scraper call timeout in seconds ───────────────────────────────────
SCRAPER_TIMEOUT_SECS = 120

# ── Parallel workers for official APIs / RSS feeds ────────────────────────
MAX_WORKERS_SCRAPE = 6

# ── JobSpy parallelism ────────────────────────────────────────────────────
# Kept modest on purpose: more parallel hits per site increases the odds of
# getting rate-limited/blocked, which would *reduce* total results. Better
# to run slow and steady overnight than fast and blocked.
MAX_WORKERS_JOBSPY = 3

# ── HTTP politeness / retry knobs for direct API and RSS calls ────────────
REQUEST_MAX_RETRIES = 3
REQUEST_BACKOFF_BASE_SECS = 1.5
REQUEST_JITTER_RANGE_SECS = (0.35, 1.05)
JOBSPY_SITE_PAUSE_RANGE_SECS = (0.15, 0.45)

# ── Maximum number of jobs handed to the LLM per run
MAX_JOBS_TO_SCORE = 1500

# ── Wall-clock time budget for the entire LLM scoring phase ───────────────
# Currently capped at 8 hours.
MAX_SCORING_SECONDS = 28800

# ── File paths ──────────────────────────────────────────────────────────────
RESUME_PATHS = ["Jessye_Levy_edu_resume.txt"]
DB_PATH = "seen_jobs.db"
APPLY_MD_PATH = "apply_list.md"
APPLY_CSV_PATH = "apply_list.csv"
MASTER_MD_PATH = "master_list.md"
MASTER_CSV_PATH = "master_list.csv"

# ── Sources allowed to have an empty job description ──────────────────────
# linkedin now fetches full descriptions (see jobs_core.scrape_jobspy_combo,
# linkedin_fetch_description=True), so a blank description there means the
# per-job fetch actually failed and should be dropped like any other source.
DESCRIPTION_OPTIONAL_SOURCES = {"weworkremotely"}

# ── Title keywords that unconditionally drop a posting before LLM scoring ─
# Candidate wants IC / senior-IC roles only — NOT people-management. "Manager"
# and "Senior" are intentionally NOT blocked: in Customer Education / CS,
# titles like "Customer Education Manager" and "Senior CSM" are standard
# IC-owns-a-program titles, not people-manager titles. True people-management
# scope (direct reports, hiring, performance reviews) is hard to detect from a
# title alone, so that nuance is instead handled in SCORING_PROMPT_TEMPLATE,
# which downgrades roles whose description signals heavy team-management duties.
# Here we only hard-block titles that are unambiguously executive/leadership
# scope regardless of context.
BLOCKED_TITLE_TERMS = [
    "director",
    "vp",
    "vice president",
    "svp",
    "evp",
    "president",
    "chief",
    "head of",
]

# ── Exceptions: titles that contain a BLOCKED_TITLE_TERM word but are
# explicitly target IC roles and must NOT be dropped.
# Checked before BLOCKED_TITLE_TERMS in is_blocked_title().
BLOCKED_TITLE_EXCEPTIONS = [
    "customer education manager",
    "learning experience manager",
    "curriculum manager",
    "l&d manager",
    "learning & development manager",
    "enablement manager",
    "training manager",
    "knowledge management manager",
]

# ── Title-level filter: previously blocked numeric/roman-numeral engineering
# levels (Software Engineer III, IC4, L5, etc). That leveling scheme doesn't
# exist in this candidate's field, so this is left in place but effectively
# inert — it should never match real Customer Education / CS job titles.
BLOCKED_LEVEL_RE = re.compile(
    r"""
    (?:
        (?:[\s\-_]|(?<=\w))[3-9]\d*\b
      | \b(?:III|IV|VI{0,3}|VII|VIII|IX|X[IVX]*)\b
      | \b(?:L|E|IC)[3-9]\d*\b
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)

# ── Title prefix "Sr" / "Sr." — previously blocked as a Senior-role signal
# for a junior candidate. Candidate is now a 12+ year senior professional
# targeting senior-IC roles, so this must NOT block "Sr." titles. Disabled
# (never matches) rather than deleted, in case downstream code references it.
SR_TITLE_BLOCKED_RE = re.compile(r"(?!)")

# ── Max postings kept from a single company per run ───────────────────────
MAX_PER_COMPANY = 6

# ── Preferred experience range for this candidate: ~5-15 years ────────────
# Candidate has 12+ years across Customer Education, Customer Success, and
# Support leadership.
PREFERRED_EXPERIENCE_RE = re.compile(
    r"(?<![-\d])\b([5-9]|1[0-5])\+?\s*(?:to\s+\d+\s*)?(?:or\s+more\s+)?"
    r"years?\s+(?:of\s+)?(?:experience|exp)\b"
    r"|\b(?:minimum|at\s+least|requires?|required|needs?)\s+"
    r"(?:of\s+)?([5-9]|1[0-5])\+?\s+years?\b",
    re.IGNORECASE,
)

# ── Experience-years filter: hard-drop roles at either extreme ───────────
#
# Candidate has 12+ years, so unlike a junior-candidate config this does NOT
# block roles asking for 3+ years (she clears that easily). Instead it drops:
#   • Clearly entry-level roles (explicitly 0-1 years / "entry level" / "new grad")
#   • Clearly executive-scope roles (15+ years), which signals Director/VP
#     scope even if the title itself slipped past BLOCKED_TITLE_TERMS.
#
# CONTEXT-AWARE: only fires when "years" appears in an actual experience-
# requirement context, to avoid false positives like "founded 8 years ago".
EXPERIENCE_HARD_BLOCK_RE = re.compile(
    r"""
    (?:
        # Executive-level ask: 15+ years of experience
        \b(?:1[5-9]|[2-9]\d)\+?\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b
      |
        # Spelled-out executive-level: fifteen/twenty+ years
        \b(?:fifteen|twenty)\s+(?:or\s+more\s+)?\+?\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b
      |
        # Explicit entry-level signal
        \bentry[\s-]level\b
      |
        \bnew\s+grad(?:uate)?\b
      |
        # "0-1 years of experience" as an upper-bound cap
        \b0\s*(?:-|–|to)\s*1\+?\s*years?\s+(?:of\s+)?experience\b
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)

# ── Total years of relevant professional experience for this candidate.
# Drives PREFERRED_EXPERIENCE_RE / EXPERIENCE_HARD_BLOCK_RE above via
# build_experience_regexes() below. Overwritten per-candidate by
# config_runtime.apply_runtime_config() from the resume-tuning step; this is
# just the bootstrap default for the sample resume.
CANDIDATE_YEARS_EXPERIENCE = 12


def _years_alternation(lo: int, hi: int) -> str:
    lo, hi = max(0, lo), max(lo, max(0, hi))
    return "|".join(str(y) for y in range(lo, hi + 1))


def build_experience_regexes(candidate_years: int) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Builds (PREFERRED_EXPERIENCE_RE, EXPERIENCE_HARD_BLOCK_RE) from the
    candidate's total years of relevant experience.

    Centralized here (rather than having the resume-tuning LLM emit raw
    regex) because a single malformed pattern from an LLM would crash the
    whole pipeline; instead only the numeric bounds are resume-derived and
    the regex construction itself stays deterministic.
    """
    years = max(0, int(candidate_years))
    pref_lo, pref_hi = max(1, years - 7), years + 3
    hard_block_floor = years + 8  # meaningfully more than the candidate has

    preferred_re = re.compile(
        rf"(?<![-\d])\b(?:{_years_alternation(pref_lo, pref_hi)})\+?\s*"
        r"(?:to\s+\d+\s*)?(?:or\s+more\s+)?years?\s+(?:of\s+)?(?:experience|exp)\b"
        rf"|\b(?:minimum|at\s+least|requires?|required|needs?)\s+(?:of\s+)?"
        rf"(?:{_years_alternation(pref_lo, pref_hi)})\+?\s+years?\b",
        re.IGNORECASE,
    )

    hard_block_parts = [
        rf"\b(?:{_years_alternation(hard_block_floor, hard_block_floor + 40)})\+?"
        r"\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b",
    ]
    if years > 2:
        # Only block entry-level postings if the candidate is themselves past
        # entry-level -- a junior candidate should still see entry roles.
        hard_block_parts += [
            r"\bentry[\s-]level\b",
            r"\bnew\s+grad(?:uate)?\b",
            r"\b0\s*(?:-|–|to)\s*1\+?\s*years?\s+(?:of\s+)?experience\b",
        ]
    hard_block_re = re.compile("(?:" + "|".join(hard_block_parts) + ")", re.IGNORECASE)
    return preferred_re, hard_block_re


# ── WeWorkRemotely RSS categories most likely to carry Customer Education /
# CS / Enablement roles. Programming-focused categories dropped; "design" kept
# since curriculum/LXD roles are sometimes filed there.
WWR_RSS_FEEDS = [
    "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
    "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss",
    "https://weworkremotely.com/categories/remote-product-jobs.rss",
    "https://weworkremotely.com/categories/remote-design-jobs.rss",
    "https://weworkremotely.com/categories/remote-all-other-jobs.rss",
]

# ── Direct-from-source ATS boards for companies in TARGET_EMPLOYER_TERMS ──
# Public JSON APIs (boards-api.greenhouse.io, api.lever.co) — the company's
# own canonical listing, not an aggregator's copy, so descriptions are
# complete and there's no Indeed/LinkedIn-style rate-limit/block risk. One
# API call returns a company's whole board (not one call per job), so this
# is also cheap relative to the per-job scrapers.
#
# Board tokens are the slug in the company's ATS URL, which doesn't always
# match how the name reads in TARGET_EMPLOYER_TERMS (e.g. "remote.com" ->
# "remote"). Every token below was live-verified against its API before
# being added. A company that migrates ATS providers just 404s on its old
# token and is silently skipped -- see scrape_greenhouse_board/scrape_lever_board
# in jobs_core.py -- so a stale token doesn't break the run, it just stops
# contributing jobs (worth re-verifying the list occasionally).
# ── Direct-from-ATS target companies. Each token is tried against BOTH the
# Greenhouse and Lever public boards APIs (see jobs_core.scrape_greenhouse /
# scrape_lever) since there's no reliable way to know upfront which ATS a
# given company uses -- a wrong guess just gets a harmless 404. Regenerated
# per candidate by tune_config_from_resume (see config_runtime.py); this is
# just the bootstrap default for the original candidate's target industry.
TARGET_COMPANY_BOARD_TOKENS = [
    "asana",
    "hubspot",
    "intercom",
    "pendo",
    "airtable",
    "calendly",
    "figma",
    "amplitude",
    "mixpanel",
    "braze",
    "klaviyo",
    "gusto",
    "remote",  # remote.com
    "webflow",
    "squarespace",
    "pandadoc",
    "coursera",
    "udemy",
    "degreed",
    "learnupon",
    "freshworks",
    "articulate",
    "360learning",
    "docebo",
]

REMOTE_ONLY_SOURCES = {"remoteok", "remotive", "himalayas", "weworkremotely"}

REMOTE_MODE_TERMS = [
    "remote",
    "hybrid",
    "work from home",
    "wfh",
    "distributed",
    "remote-first",
    "remote first",
]

US_ONLY_TERMS = [
    "united states",
    "united states of america",
    "usa",
    "us only",
    "usa only",
    "us-based",
    "us based",
    "u.s.-based",
    "continental us",
    "contiguous us",
    "remote us",
    "us remote",
    "remote united states",
    "remote, united states",
    "united states only",
    "must be based in the us",
    "must be located in the us",
    "must be located in the united states",
    "within the united states",
    "authorized to work in the united states",
]

GLOBAL_REMOTE_TERMS = [
    "anywhere in the world",
    "worldwide",
    "remote anywhere",
    "work from anywhere",
    "global remote",
]

NON_US_COUNTRY_TERMS = [
    "canada",
    "mexico",
    "united kingdom",
    " uk ",
    "emea",
    "europe",
    "european",
    "latam",
    "latin america",
    "apac",
    "australia",
    "new zealand",
    "ireland",
    "germany",
    "france",
    "spain",
    "portugal",
    "italy",
    "switzerland",
    "netherlands",
    "belgium",
    "austria",
    "poland",
    "czechia",
    "czech republic",
    "slovakia",
    "slovenia",
    "croatia",
    "romania",
    "bulgaria",
    "hungary",
    "greece",
    "turkey",
    "ukraine",
    "india",
    "philippines",
    "singapore",
    "japan",
    "south korea",
    "sri lanka",
    "south africa",
    "argentina",
    "brazil",
    "colombia",
]

# ── Titles that count as a direct match to the candidate's target roles ───
DIRECT_ROLE_TITLE_TERMS = [
    "customer education manager",
    "customer education specialist",
    "customer education lead",
    "customer education program manager",
    "learning experience designer",
    "learning experience manager",
    "curriculum designer",
    "curriculum manager",
    "curriculum development manager",
    "instructional designer",
    "instructional systems designer",
    "learning and development manager",
    "learning & development manager",
    "l&d manager",
    "l&d program manager",
    "training manager",
    "training specialist",
    "training program manager",
    "customer training manager",
    "customer training specialist",
    "customer enablement manager",
    "customer enablement specialist",
    "product education manager",
    "product education specialist",
    "technical curriculum developer",
    "onboarding program manager",
    "customer onboarding manager",
    "customer success manager",
    "senior customer success manager",
    "strategic customer success manager",
    "customer success lead",
    "customer success operations manager",
    "customer success enablement manager",
    "customer experience manager",
    "customer support manager",
    "support enablement manager",
    "support training manager",
    "knowledge management manager",
    "knowledge base manager",
    "lms administrator",
    "learning systems manager",
    "education program manager",
    "academy program manager",
    "technical writer",
    "documentation manager",
    "e-learning developer",
    "e-learning specialist",
    "enablement manager",
    "sales enablement manager",
    "partner enablement manager",
    "customer advocacy manager",
    "community and education manager",
    "customer community manager",
    "content strategist",
]

# ── Signal terms for roles that involve building a customer education /
# enablement program from scratch — a direct strength given the candidate
# built and scaled Front Academy from the ground up.
PROGRAM_BUILDER_SIGNAL_TERMS = [
    "build our education program",
    "build the education program",
    "first education hire",
    "founding education hire",
    "build from the ground up",
    "0 to 1",
    "zero to one",
    "build the curriculum",
    "build the academy",
    "stand up a customer education",
    "establish our customer education",
    "greenfield",
    "early-stage program",
]

# ── Softer/related title fragments used for fuzzy matching ────────────────
SOFT_ROLE_TITLE_TERMS = [
    "specialist",
    "coordinator",
    "administrator",
    "consultant",
    "advisor",
    "producer",
    "designer",
    "strategist",
]

# ── Context terms confirming a job is in the candidate's actual domain
# (SaaS/B2B customer education, enablement, and success) rather than an
# unrelated field that happens to share a title fragment.
TECH_CONTEXT_TERMS = [
    "saas",
    "b2b",
    "software",
    "platform",
    "product",
    "customer",
    "client",
    "onboarding",
    "adoption",
    "enablement",
    "curriculum",
    "training",
    "e-learning",
    "elearning",
    "lms",
    "learning management system",
    "content",
    "video",
    "ai",
    "generative ai",
]

PEOPLE_FORWARD_TERMS = [
    "client-facing",
    "customer-facing",
    "customer success",
    "stakeholder",
    "cross-functional",
    "cross functional",
    "presentation",
    "presentations",
    "demo",
    "demos",
    "facilitation",
    "workshop",
    "webinar",
    "onboarding",
    "training",
    "pre-sales",
    "post-sales",
]

STARTUP_SIGNAL_TERMS = [
    "startup",
    "start-up",
    "seed",
    "series a",
    "series b",
    "venture-backed",
    "venture backed",
    "small team",
    "lean team",
    "early stage",
    "early-stage",
    "0 to 1",
    "zero to one",
    "founding",
    "flat hierarchy",
    "flat organization",
    "hands-on team",
    "direct access to leadership",
    "bootstrapped",
    "profitable",
]

# ── Signals that a role sits in the candidate's core SaaS / EdTech / CX
# domain, where her Front Academy background is directly transferable.
SAAS_EDTECH_SIGNAL_TERMS = [
    "saas",
    "b2b software",
    "edtech",
    "ed-tech",
    "e-learning",
    "elearning",
    "lms",
    "learning management system",
    "customer communication",
    "help desk",
    "helpdesk",
    "collaboration software",
    "productivity software",
    "workflow software",
    "customer engagement platform",
    "knowledge base",
    "self-serve onboarding",
    "product-led growth",
    "plg",
]

CONTRACT_TERMS = [
    "contract",
    "contractor",
    "temporary",
    "consulting",
    "independent contractor",
    "freelance",
]

# ── Tools/platforms from the candidate's actual stack — used the same way
# STACK_MATCH_TERMS worked for a software candidate's programming languages:
# a positive signal of direct tool-overlap with the job posting.
STACK_MATCH_TERMS = [
    "gainsight",
    "northpass",
    "zendesk",
    "salesforce",
    "hubspot",
    "intercom",
    "pendo",
    "chameleon",
    "appcues",
    "userpilot",
    "whatfix",
    "notion",
    "descript",
    "loom",
    "wistia",
    "vimeo",
    "canva",
    "adobe",
    "articulate",
    "captivate",
    "camtasia",
    "figma",
    "google workspace",
    "lms",
    "learning management system",
    "chatgpt",
    "openai",
    "claude",
    "anthropic",
    "gemini",
    "tableau",
    "looker",
    "mixpanel",
    "amplitude",
]

# ── Not applicable to this candidate's field. The prior config used these to
# hard-drop jobs whose primary tech stack was an incompatible programming
# language (Ruby, PHP, Java, etc.) — there's no equivalent "incompatible
# stack" concept for Customer Education / CX roles, so both are left empty
# rather than repurposed with a poor-fit heuristic.
INCOMPATIBLE_STACK_SIGNALS: list[list[str]] = []
STACK_FREQUENCY_BLOCK_TERMS: list[str] = []

# ── Companies with extremely high applicant volume for CS/CX/Education roles
# too — dropped regardless of field, since the odds of a cold application
# landing are low relative to the effort. Includes a few oversized players
# in the CX/enablement space itself (Salesforce/Slack, ServiceNow, Workday).
BLOCKED_COMPANIES: frozenset[str] = frozenset({})

# ── Companies identified as especially strong fits: mid-size B2B SaaS,
# customer engagement platforms, and EdTech/LMS vendors where the candidate's
# Front Academy background (owning a customer education program end-to-end,
# 25+ courses, 50K+ enrollments) is a direct, differentiated asset. Matching
# against job.company gives a heuristic bonus (see heuristic_fit_adjustment).
# Deliberately mid-size rather than mega-cap — lower applicant volume, better
# odds, and this is where a "built the program from scratch" story lands best.
TARGET_EMPLOYER_TERMS: list[str] = [
    "intercom",
    "zendesk",
    "hubspot",
    "gainsight",
    "pendo",
    "gong",
    "chorus.ai",
    "freshworks",
    "freshdesk",
    "help scout",
    "drift",
    "notion",
    "loom",
    "asana",
    "monday.com",
    "clickup",
    "airtable",
    "calendly",
    "canva",
    "figma",
    "miro",
    "segment",
    "amplitude",
    "mixpanel",
    "braze",
    "klaviyo",
    "customer.io",
    "vanta",
    "rippling",
    "gusto",
    "deel",
    "remote.com",
    "webflow",
    "squarespace",
    "docusign",
    "pandadoc",
    "wistia",
    "articulate",
    "coursera",
    "udemy",
    "degreed",
    "360learning",
    "skilljar",
    "thought industries",
    "workramp",
    "learnupon",
    "absorb lms",
    "docebo",
    "talentlms",
    "guru",
    "userpilot",
    "appcues",
    "chameleon",
    "storylane",
    "arcade",
    "navattic",
]

MASTER_LIST_MAX_AGE_DAYS = 30

# ai prompt
# --- Add these to constants.py ---

SCORING_SYSTEM_PROMPT = (
    "You are a strict, objective recruiter matching profiles against job descriptions. "
    "Output valid JSON only with 'score', 'reason', and 'summary'."
)

SCORING_DESCRIPTION_MAX_CHARS = 8000

# ── Fixed prompt shell. The candidate-specific judgment (background, knockout
# criteria, ideal-fit description, scoring-band anchors) lives entirely in
# SCORING_RUBRIC below, which is regenerated per candidate by "tune from
# resume" (see config_runtime.tune_config_from_resume) and flows through the
# same per-client config as every other tunable field. This shell never
# changes between candidates.
SCORING_PROMPT_TEMPLATE = (
    "You are evaluating whether a job posting is a realistic fit for a candidate. Score honestly — do not inflate.\n\n"
    "{scoring_rubric}\n"
    "JOB TO EVALUATE:\n"
    "Title: {title}\n"
    "Company: {company}\n"
    "Location: {location}\n"
    "Employment Type: {employment_type}\n"
    "Job Description Snippet:\n{description}\n\n"
    "Respond with JSON containing three fields:\n"
    "- 'score': integer 0-100 per the rubric above.\n"
    "- 'reason': your internal scoring rationale (not shown to the candidate).\n"
    "- 'summary': a candidate-facing summary of the role itself, in 4 sentences or fewer, covering the most "
    "pertinent information (e.g. what the role does day-to-day, key responsibilities, and standout requirements "
    "or qualifications). Do not mention the candidate, the score, or fit in the summary — describe the job only.\n"
)

# ── Default candidate rubric, used until a UI client tunes their own from a
# resume (see config_runtime.tune_config_from_resume). This is Jessye's
# current hand-tuned rubric, preserved as the default so `make run` / the CLI
# path behaves exactly as before for her.
SCORING_RUBRIC = (
    "CANDIDATE BACKGROUND DISCLOSURE:\n"
    "- 12+ years of experience in Customer Education, Customer Success, and Customer Support leadership, "
    "primarily at Front (a B2B SaaS company).\n"
    "- Currently the primary owner of Front Academy, Front's customer education program: defined the education "
    "strategy, revamped and launched 25+ courses with 50,000+ enrollments, 71% completion rate, 4.5/5 learner rating.\n"
    "- Core skills: curriculum design, learning experience design (LXD), instructional design, customer onboarding "
    "and adoption, product launch enablement, technical writing, video-based learning, LMS administration, and "
    "data-driven program optimization.\n"
    "- Heavy hands-on use of generative AI tools (ChatGPT, Claude, Gemini) to accelerate content development and "
    "production, and has developed launch education specifically for AI product features.\n"
    "- Prior experience as a Customer Support Lead (led and coached a distributed global support team) and a "
    "Senior Customer Success Manager (owned $700K ARR portfolio, onboarding through renewal/expansion).\n"
    "- Holds a BS in Graphic Communications (Cal Poly San Luis Obispo, 2014) — a bachelor's degree, but not in "
    "Instructional Design, Education, or a technical field.\n"
    "- CANDIDATE PREFERENCE: seeking individual-contributor or senior-IC roles. NOT currently looking for "
    "people-management roles (i.e., roles centered on managing a team of direct reports, hiring/firing, and "
    "performance management as the core function), even though she has that experience from the Support Lead role.\n\n"
    "STRICT KNOCKOUT CRITERIA (SCORE 0-40):\n"
    "1. PEOPLE-MANAGEMENT CORE FUNCTION: If the role's primary responsibility is managing a team of direct reports "
    "(e.g., 'will manage a team of X', 'hire and manage the education/enablement team', people-manager job level), "
    "score it low — this is an IC-only search.\n"
    "2. ADVANCED-DEGREE-SPECIFIC REQUIREMENT: If the description mandates a Master's in Education, Instructional "
    "Design, or a specific technical/scientific degree with NO 'or equivalent experience' clause, knock this out. "
    "The candidate has a BS in Graphic Communications, not an education or ID degree.\n"
    "3. UNREALISTIC SENIORITY: If the role explicitly requires 15+ years of experience or is scoped as Director/VP "
    "level despite the title, treat it as out of scope — the candidate is targeting senior-IC roles.\n"
    "4. WRONG DOMAIN ENTIRELY: If the role is a hands-on software engineering, data engineering, or purely "
    "technical development role with no customer-facing, education, or content component, score below 40.\n\n"
    "IDEAL FIT HIGHLIGHTS (SCORE 70-100):\n"
    "- Customer Education, Curriculum Design, Instructional Design, or Learning Experience Design roles at B2B "
    "SaaS companies, especially ones that involve building or scaling a program (not just maintaining one).\n"
    "- Roles blending video-based learning, LMS administration, and cross-functional work with Product, Product "
    "Marketing, Sales, Support, or Customer Success.\n"
    "- Roles that explicitly value or reward fluency with generative AI tools for content creation and production.\n"
    "- Senior Customer Success Manager, Customer Success Enablement, or Customer Experience roles at SaaS "
    "companies where the candidate's full post-sales lifecycle background (onboarding through renewal/expansion) "
    "is directly transferable.\n\n"
    "STEPPING-STONE / ADJACENT ROLES (SCORE 60-80, do not penalize for being 'less senior'):\n"
    "- Customer Enablement, Sales Enablement, or Partner Enablement roles — adjacent skill set, strong transfer.\n"
    "- Knowledge Management, Documentation, or Technical Writing roles at SaaS companies — she already produces "
    "written and video content at scale.\n"
    "- Support Training or Support Enablement roles — direct overlap with her Customer Support Lead experience.\n"
    "- Contract or contract-to-hire roles. Do not penalize for being short-term or agency-sourced; these are valid.\n"
    "- Roles at small-to-mid-size companies (under ~500 employees). Smaller/lesser-known companies have far less "
    "applicant volume and are a deliberate part of this candidate's strategy.\n\n"
    "SCORING RULES:\n"
    "- 85-100: Exceptional match. Customer Education / Curriculum / LXD ownership role at a SaaS company, "
    "IC or senior-IC scope, values AI-tool fluency.\n"
    "- 70-84: Strong match. Fits her skill set well (education, enablement, or CS), realistic IC scope, no degree "
    "or seniority barriers.\n"
    "- 50-69: Marginal fit. Adjacent domain or some scope stretch, but not disqualifying.\n"
    "- 0-49: CRITICAL BLOCK. Core people-management role, mandatory unrelated advanced degree with no experience "
    "alternative, executive-level scope (15+ yrs / Director+), or unrelated technical domain.\n\n"
)
