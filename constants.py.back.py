import re

OLLAMA_MODEL = "llama3.1"

# ── Minimum score (0-100) a job must receive from the LLM to appear in output
# Set to 50 to align with the LLM rubric: 50-69 = "Marginal fit, not disqualifying".
# The heuristic adjustment on top means a raw-50 job often ends up 60-70 in the
# final score, so this threshold doesn't let junk through — it just stops
# cutting off genuinely viable borderline matches.
MIN_MATCH_SCORE = 50

CSV_FIELDS = [
    "score",
    "llm_score",
    "title",
    "company",
    "location",
    "employment_type",
    "source",
    "date_found",
    "fit_signals",
    "reason",
    "url",
    "description",
]

# ── Job title search terms sent to every scraper ──────────────────────────
SEARCH_TERMS = [
    "Software Engineer",
    "Frontend Engineer",
    "Full Stack Engineer",
    "Product Engineer",
    "Founding Engineer",
    "Implementation Engineer",
    "Implementation Consultant",
    "Integration Engineer",
    "Application Engineer",
    "Field Applications Engineer",
    "Field Service Engineer",
    "Onboarding Engineer",
    "Technical Support Engineer",
    "Support Engineer",
    "Solutions Engineer",
    "Solutions Architect",
    "Customer Success Engineer",
    "Sales Engineer",
    "Technical Consultant",
    "Technical Account Manager",
    "IoT Engineer",
    "Embedded Systems Engineer",
    "Platform Engineer",
    "Clinical Applications Engineer",
    "Technical Writer",
    "Junior Software Engineer",
    "Associate Software Engineer",
    "Software Engineer I",
    "Junior Frontend Engineer",
    "Junior Full Stack Engineer",
    "Junior Developer",
    "Associate Engineer",
    "Implementation Specialist",
    "Technical Implementation Specialist",
    "Customer Onboarding Specialist",
    "Customer Solutions Engineer",
    "Field Engineer",
    "Deployment Specialist",
    "Technical Support Specialist",
    "Customer Support Engineer",
    "Clinical Solutions Engineer",
    "Healthcare IT Engineer",
    "QA Engineer",
    "QA Automation Engineer",
    "Test Automation Engineer",
    "DevOps Engineer",
    "Junior DevOps Engineer",
    "Site Reliability Engineer",
    "IT Support Specialist",
    "Contract Software Engineer",
    "Forward Deployed Engineer",
    "Developer Advocate",
    "Customer Engineer",
    "Contract DevOps Engineer",
    "Contract QA Engineer",
    "Software Engineer II",
    "Mobile Developer",
    "React Native Developer",
    "Backend Engineer",
    "Backend Developer",
    "Build Engineer",
    "Release Engineer",
    "Cloud Engineer",
    "Infrastructure Engineer",
    "SDET",
    "Technical Product Manager",
    "Technical Program Manager",
    "Embedded Software Engineer",
    "IoT Software Engineer",
    "Developer Experience Engineer",
    "Customer Engineer",
    "Field Clinical Specialist",
    "Technical Clinical Specialist",
    "Clinical Support Engineer",
    "Field Technical Specialist",
    "Field Technical Engineer",
    "Field Clinical Engineer",
    "Medical Device Engineer",
    "Biomedical Service Engineer",
    "Systems Engineer",
    "Controls Engineer",
    "Automation Engineer",
    "Instrumentation Engineer",
]

# ── Geographic locations passed to jobspy scrapers ────────────────────────
# Includes nearby metro cities since postings are often tagged to a specific
# suburb rather than "Portland, OR" / "Seattle, WA" directly.
JOBSPY_LOCATIONS = [
    "Portland, OR",
    "Vancouver, WA",
    "Beaverton, OR",
    "Hillsboro, OR",
    "Seattle, WA",
    "Bellevue, WA",
    "Redmond, WA",
]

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
RESUME_PATHS = ["resume.txt"]
DB_PATH = "seen_jobs.db"
APPLY_MD_PATH = "apply_list.md"
APPLY_CSV_PATH = "apply_list.csv"
MASTER_MD_PATH = "master_list.md"
MASTER_CSV_PATH = "master_list.csv"

# ── Sources allowed to have an empty job description ──────────────────────
DESCRIPTION_OPTIONAL_SOURCES = {"weworkremotely"}

# ── Title keywords that unconditionally drop a posting before LLM scoring ─
# NOTE: "manager" here catches people-management roles (Engineering Manager,
# Product Manager, Operations Manager) which are out of scope. However, some
# valuable IC roles contain "manager" in title — those are carved out below
# in BLOCKED_TITLE_EXCEPTIONS, which is checked first in is_blocked_title().
BLOCKED_TITLE_TERMS = [
    "senior",
    "staff",
    "principal",
    "principle",
    "lead",
    "manager",
    "director",
    "vp",
    "vice president",
    "president",
    "chief",
    "head of",
]

# ── Exceptions: titles that contain a BLOCKED_TITLE_TERM word but are
# explicitly target IC roles and must NOT be dropped.
# Checked before BLOCKED_TITLE_TERMS in is_blocked_title().
BLOCKED_TITLE_EXCEPTIONS = [
    "technical account manager",
    "technical product manager",
    "technical program manager",
]

# ── Title-level filter: blocks numeric/roman-numeral level 3+ roles ────────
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

# ── Title prefix "Sr" / "Sr." — abbreviation for Senior ──────────────────
SR_TITLE_BLOCKED_RE = re.compile(r"(?<![a-z])sr\.?(?![a-z])")

# ── Max postings kept from a single company per run ───────────────────────
MAX_PER_COMPANY = 6

# ── Preferred range: 0-2 years ────────────────
PREFERRED_EXPERIENCE_RE = re.compile(
    r"(?<![-\d])\b([0-3])\+?\s*(?:to\s+\d+\s*)?(?:or\s+more\s+)?"
    r"years?\s+(?:of\s+)?(?:experience|exp)\b"
    r"|\b(?:minimum|at\s+least|requires?|required|needs?)\s+"
    r"(?:of\s+)?([0-3])\+?\s+years?\b",
    re.IGNORECASE,
)

# ── Experience-years filter: hard-drop roles requiring 3+ years ──────────
#
# CONTEXT-AWARE: only fires when "years" appears in an actual experience-
# requirement context. The previous regex matched bare numbers ("8 years")
# anywhere in the description, causing false positives on phrases like
# "founded 8 years ago", "10 years in the industry", "five years of R&D
# investment" — silently dropping many valid jobs before the LLM saw them.
#
# The fix requires one of:
#   • "N years of [modifiers] experience"  — "experience" must follow
#   • "N years experience"                 — shortened form, still needs "experience"
#   • A requirement verb before the number — "requires/minimum/at least N years"
#   • Spelled-out equivalents of the above
EXPERIENCE_HARD_BLOCK_RE = re.compile(
    r"""
    (?:
        # "N+ years of [modifiers] experience" — the + sign marks it as a requirement
        # Avoids: "Our company has 8 years of industry experience" (no + sign)
        \b(?:[3-9]|\d{2,})\+\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b
      |
        # "N years of experience required/needed/preferred" — trailing keyword confirms requirement
        # Catches: "3 years of experience required", "5 years of experience preferred"
        \b(?:[3-9]|\d{2,})\+?\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\s+(?:requir\w*|needed|preferred|minimum)\b
      |
        # Range "N-M years of experience" where upper bound >= 4
        \b\d+\s*(?:-|–|to)\s*(?:[4-9]|\d{2,})\+?\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b
      |
        # "N years experience" — no "of", N >= 3 (shorthand form, always a requirement)
        \b(?:[3-9]|\d{2,})\+?\s*years?\s+experience\b
      |
        # Requirement verb before number — "requires/minimum/at least N years"
        # No "experience" word needed; the verb supplies the context
        \b(?:minimum|at\s+least|require[sd]?|must\s+have|need[sd]?)\s+(?:of\s+)?
        (?:(?:[3-9]|\d{2,})\+?|three|four|five|six|seven|eight|nine|ten)\s*\+?\s*years?\b
      |
        # Spelled-out: "four/five/.../ten years of [modifiers] experience"
        \b(?:three|four|five|six|seven|eight|nine|ten)\s+(?:or\s+more\s+)?\+?\s*years?\s+of\s+(?:[\w-]+\s+){0,4}experience\b
      |
        # Spelled-out: "four years experience" (no "of")
        \b(?:three|four|five|six|seven|eight|nine|ten)\s+\+?\s*years?\s+experience\b
      |
        # "three plus years" / "three+ years"
        \bthree\s*(?:plus|\+)\s*years?\b
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)

WWR_RSS_FEEDS = [
    "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
    "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss",
    "https://weworkremotely.com/categories/remote-product-jobs.rss",
    "https://weworkremotely.com/categories/remote-all-other-jobs.rss",
]

REMOTE_ONLY_SOURCES = {"remoteok", "remotive", "himalayas", "weworkremotely"}

TARGET_LOCATION_PATTERNS = (
    re.compile(r"\bportland\b(?:[^a-z]+|\s+)(?:or|oregon)\b", re.IGNORECASE),
    re.compile(r"\bseattle\b(?:[^a-z]+|\s+)(?:wa|washington)\b", re.IGNORECASE),
    re.compile(r"\bremote\b", re.IGNORECASE),
)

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

DIRECT_ROLE_TITLE_TERMS = [
    "software engineer",
    "software developer",
    "frontend engineer",
    "frontend developer",
    "full stack engineer",
    "full stack developer",
    "web developer",
    "product engineer",
    "founding engineer",
    "implementation engineer",
    "implementation consultant",
    "implementation specialist",
    "integration engineer",
    "integration consultant",
    "integration specialist",
    "deployment engineer",
    "solutions engineer",
    "solutions consultant",
    "solutions architect",
    "technical support engineer",
    "customer support engineer",
    "support engineer",
    "technical support engineer",
    "product support engineer",
    "customer success engineer",
    "customer success specialist",
    "customer engineer",
    "onboarding engineer",
    "application engineer",
    "applications engineer",
    "field application engineer",
    "field applications engineer",
    "field service engineer",
    "Field Clinical Specialist",
    "Technical Clinical Specialist",
    "Clinical Support Engineer",
    "Field Technical Specialist",
    "Field Technical Engineer",
    "sales engineer",
    "technical consultant",
    "technical account manager",
    "forward deployed engineer",
    "iot engineer",
    "embedded systems engineer",
    "field application engineer",
    "platform engineer",
    "developer advocate",
    "technical writer",
    "clinical applications engineer",
    "qa engineer",
    "qa automation engineer",
    "test automation engineer",
    "automation engineer",
    "sdet",
    "devops engineer",
    "site reliability engineer",
    "sre",
    "it support specialist",
    "desktop support",
    "technical support specialist",
    "backend engineer",
    "backend developer",
    "mobile developer",
    "react native developer",
    "cloud engineer",
    "infrastructure engineer",
    "build engineer",
    "release engineer",
    "customer engineer",
    "technical product manager",
    "technical program manager",
    "embedded software engineer",
    "iot software engineer",
    "developer experience engineer",
    "react developer",
    "react native developer",
    "typescript developer",
    "javascript developer",
    "node.js developer",
    "software development engineer",
    "full stack developer",
    "full stack engineer",
]

FOUNDING_ENGINEER_SIGNAL_TERMS = [
    "founding engineer",
    "first engineer",
    "early engineer",
    "engineer #1",
    "first technical hire",
    "first hire",
    "founding team",
    "generalist engineer",
    "greenfield",
    "0 to 1",
    "zero to one",
    "build from scratch",
    "build the infrastructure",
    "wear many hats",
    "wear multiple hats",
    "early-stage team",
    "pre-product-market",
    "post-series a",
    "post series a",
]

SOFT_ROLE_TITLE_TERMS = [
    "consultant",
    "architect",
    "support",
    "implementation",
    "integration",
    "deployment",
    "solutions",
    "application",
    "field",
]

TECH_CONTEXT_TERMS = [
    "software",
    "saas",
    "api",
    "cloud",
    "platform",
    "integration",
    "technical",
    "implementation",
    "deployment",
    "automation",
    "data",
    "security",
    "product",
    "engineering",
    "developer",
    "customer",
    "client",
    "support",
    "healthcare",
    "ble",
    "bluetooth",
    "hardware-in-the-loop",
    "telemetry",
    "edge computing",
]

PEOPLE_FORWARD_TERMS = [
    "client-facing",
    "customer-facing",
    "customer success",
    "stakeholder",
    "cross-functional",
    "cross functional",
    "technical presentation",
    "technical presentations",
    "demo",
    "demos",
    "scoping",
    "requirements gathering",
    "implementation",
    "deployment",
    "on-site deployment",
    "onsite deployment",
    "training",
    "workshop",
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

HEALTHCARE_SIGNAL_TERMS = [
    "healthcare",
    "health tech",
    "healthtech",
    "medtech",
    "med tech",
    "clinical",
    "patient",
    "hospital",
    "medical device",
    "public health",
    "first responder",
    "ems",
    "emt",
    "paramedic",
    "emergency response",
    "ambulance",
    "care coordination",
    "provider",
    "clinic",
    "life sciences",
    "iot",
    "internet of things",
    "embedded",
    "sensor",
    "biomedical",
    "biomed",
    "field deployment",
    "cad",
    "rms",
    "e911",
    "ng911",
    "public safety",
    "dispatch software",
    "telemetry",
    "gis",
    "geospatial",
    "mapping",
    "situational awareness",
    "incident management",
    "interoperability",
]

CONTRACT_TERMS = [
    "contract",
    "contractor",
    "temporary",
    "consulting",
    "independent contractor",
    "freelance",
]

STACK_MATCH_TERMS = [
    "typescript",
    "javascript",
    "react",
    "react native",
    "next.js",
    "expo",
    "node.js",
    "nodejs",
    "go",
    "golang",
    "python",
    "docker",
    "github actions",
    "ci/cd",
    "supabase",
    "influxdb",
    "mqtt",
    "esp32",
    "arduino",
    "ble",
    "bluetooth",
    "edgex",
    "d3.js",
    "d3",
    "tailwind",
    "websocket",
    "websockets",
    "bun",
    "expo",
    "terraform",
    "ansible",
    "jenkins",
    "playwright",
    "pytest",
    "jest",
    "c++",
    "postgresql",
    "postgres",
    "redis",
    "mariadb",
    "sqlite",
    "nginx",
    "grafana",
    "linux",
    "shell",
]

# ── Pre-LLM stack mismatch filter ─────────────────────────────────────────
# If ALL terms in any sublist appear in the job text AND none of STACK_MATCH_TERMS
# match, the job is dropped before the LLM ever sees it.
INCOMPATIBLE_STACK_SIGNALS: list[list[str]] = [
    ["ruby", "rails"],
    ["ruby on rails"],
    ["php", "laravel"],
    ["php", "symfony"],
    ["php", "wordpress"],
    ["drupal"],
    [".net", "c#"],
    ["asp.net"],
    ["spring boot"],
    ["spring framework", "java"],
    ["java", "maven"],
    ["java", "hibernate"],
    ["swift"],
    ["kotlin", "android studio"],
    ["scala", "akka"],
    ["elixir", "phoenix"],
    ["perl"],
    ["oracle"],
    ["salesforce", "apex"],
]

# ── Single-term high-frequency stack blockers ─────────────────────────────
# Jobs that mention these 3+ times AND have zero STACK_MATCH_TERMS overlap
# are dropped
STACK_FREQUENCY_BLOCK_TERMS: list[str] = [
    "ruby",
    "laravel",
    "drupal",
    "magento",
    "perl",
]

BLOCKED_COMPANIES: frozenset[str] = frozenset(
    {
        "google",
        "alphabet",
        "meta",
        "facebook",
        "instagram",
        "netflix",
        "amazon",
        "aws",
        "apple",
        "microsoft",
        "oracle",
        "ibm",
        "sap",
        "intel",
        "nvidia",
        "qualcomm",
        "amd",
        "cisco",
        "twitter",
        "x corp",
        "snapchat",
        "snap",
        "tiktok",
        "bytedance",
        "discord",
        "uber",
        "lyft",
        "doordash",
        "instacart",
        "airbnb",
        "adobe",
        "spotify",
        "databricks",
        "snowflake",
        "palantir",
        "stripe",
        "square",
        "block",
        "zoom",
        "slack",
        "atlassian",
        "dropbox",
        "linkedin",
    }
)

# ── Employers identified as especially strong fits given clinical + medical device + IoT background. Matching against
# job.company gives a heuristic bonus (see heuristic_fit_adjustment). Essentially this is to help target companies you are a strong candidate for.
TARGET_EMPLOYER_TERMS: list[str] = [
    "oregon health & science university",
    "ohsu",
    "providence",
    "cambia health",
    "moda health",
    "careoregon",
    "kaiser permanente",
    "legacy health",
    "uw medicine",
    "philips",
    "irhythm",
    "masimo",
    "nihon kohden",
    "natus medical",
    "stryker",
    "dexcom",
    "zimmer biomet",
    "commure",
    "medallion",
    "accolade",
    "arcadia",
    "innovaccer",
    "clipboard health",
    "transcarent",
    "98point6",
    "nuvolo",
    "lightbeam health",
    "samsara",
    "particle",
    "blues wireless",
    "teksystems",
    "robert half",
    "insight global",
    "akkodis",
    "profocus",
    "vanderhouwen",
    "cinder",
    "john deere",
    "trimble",
    "climate llc",
    "bowery farming",
    "plenty",
    "granicus",
    "tyler technologies",
    "esri",
    "palantir",
    "axon",
    "mark43",
    "rapidos",
    "Tyler Technologies",
    "central square",
    "motoroala solutions",
    "carbyne",
    "cradlepoint",
    "Saluda Medical",
    "Medtronic",
    "Abbott",
    "Boston Scientific",
    "Edwards Lifesciences",
    "Intuitive",
    "Biotronik",
]

MASTER_LIST_MAX_AGE_DAYS = 30

# ai prompt
# --- Add these to constants.py ---

SCORING_SYSTEM_PROMPT = (
    "You are a strict, objective recruiter matching profiles against job descriptions. "
    "Output valid JSON only with 'score' and 'reason'."
)

SCORING_DESCRIPTION_MAX_CHARS = 8000

SCORING_PROMPT_TEMPLATE = (
    "You are evaluating whether a job posting is a realistic fit for a candidate. Score honestly — do not inflate.\n\n"
    "CANDIDATE BACKGROUND DISCLOSURE:\n"
    "- Self-taught Software Engineer with ~2 years of professional, employed production experience "
    "(TypeScript/React/Node.js, Go, Python, C++, Docker, CI/CD, IoT/embedded with ESP32/Arduino).\n"
    "- DOES NOT HOLD A COLLEGE DEGREE (No BS, MS, or BA in Computer Science or related fields).\n"
    "- Background includes ~5 years in EMS as an EMT and ACLS Paramedic in a high-acuity 911 system.\n"
    "- Background includes ~3.5 years as a Field Service Representative for medical sterilization "
    "equipment, working directly in hospital OR/SPD environments.\n"
    "- Nearly a decade of additional experience as a volunteer firefighter.\n\n"
    "STRICT KNOCKOUT CRITERIA (SCORE 0-40):\n"
    "1. MANDATORY DEGREE: If the description states ANY Bachelor's, Master's, or PhD is strictly REQUIRED (e.g., 'BS/BA', 'Bachelor\\'s degree'), and it does NOT explicitly include an 'or equivalent experience' / 'or self-taught background' clause, you must knock out this job immediately. The candidate has NO degree.\n"
    "2. UNREALISTIC SENIORITY: If the role explicitly requires 3+ years of professional engineering experience, give it an automatic failing score. The candidate has 2 years of engineering experience.\n"
    "3. INCOMPATIBLE TECH STACK: If the role's PRIMARY programming language or framework is Ruby on Rails, PHP/Laravel, Java Spring Boot, .NET/C#, Swift (iOS native), or Kotlin (Android native) — and the candidate's stack (TypeScript, React, Node.js, Python, Go, Docker) is not mentioned at all — score below 40.\n\n"
    "IDEAL FIT HIGHLIGHTS (SCORE 70-100):\n"
    "- Full-stack or frontend roles leveraging TypeScript/JavaScript, React, Node.js, REST APIs, SQL, and Docker.\n"
    "- IoT or embedded roles utilizing hardware protocols, microcontrollers (ESP32/Arduino), MQTT, or physical telemetry.\n"
    "- 'Bridge' engineering roles that demand massive customer, technical client, or on-site field interface where a technical background combined with former Paramedic/Field Service communication skills is a massive competitive advantage (e.g., Implementation, Solutions, Support, Field Application, Integration, or Tech Consultant roles).\n"
    "- Companies operating in healthcare, medtech, life sciences, public safety, logistics, aerospace/satellite infrastructure, agriculture, AgTech, or municipal/civic tech where domain familiarity adds immediate value.\n\n"
    "STEPPING-STONE ROLES (SCORE 60-80, do not penalize for being 'less senior'):\n"
    "- QA Engineer / SDET / Test Automation Engineer roles, especially ones mentioning Cypress, Playwright, "
    "Selenium, Jest, Pytest, or CI/CD test pipelines. The candidate has real E2E and hardware-in-the-loop "
    "testing experience.\n"
    "- Junior/Associate DevOps, Platform, or Site Reliability Engineer roles involving Docker, CI/CD, Linux, "
    "and cloud infrastructure. The candidate has direct production experience here.\n"
    "- IT Support / Technical Support / Help Desk roles at hospital systems or healthcare organizations "
    "(e.g. OHSU, Providence, Kaiser, Legacy Health, Cambia). These are realistic, lower-barrier entry points "
    "with strong internal mobility into engineering or clinical systems roles, and the candidate's clinical "
    "background is a direct asset here.\n"
    "- Contract or contract-to-hire roles, including those staffed through agencies (e.g. TEKsystems, "
    "Robert Half, Insight Global, Akkodis). Do not penalize for being agency-sourced or short-term; these "
    "are valid.\n"
    "- Roles at small companies (under ~50-200 employees). "
    "Smaller/lesser-known companies have far less applicant volume and are a deliberate part of this "
    "candidate's strategy.\n\n"
    "SCORING RULES:\n"
    "- 85-100: Exceptional match. Strongly utilizes technical skills AND directly leverages clinical/field-service domain experience.\n"
    "- 70-84: High-speed developer or implementation role. Fits the tech stack well, lacks degree barriers, realistic mid/junior scope.\n"
    "- 50-69: Marginal fit. Missing some stack overlap or stretch in scope, but not disqualifying.\n"
    "- 0-49: CRITICAL BLOCK. Mandatory degree requirement with no experience alternative, too senior (4+ yrs), or primary stack completely incompatible.\n\n"
    "JOB TO EVALUATE:\n"
    "Title: {title}\n"
    "Company: {company}\n"
    "Location: {location}\n"
    "Employment Type: {employment_type}\n"
    "Job Description Snippet:\n{description}\n"
)
