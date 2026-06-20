-- ══════════════════════════════════════════════════════════════════
-- PlaceMux · Phase 2 · Task 2: Job Posting with Skill Thresholds
-- Data Analyst — Job-Supply Instrumentation
-- Deliverable SQL: event table + jobs_posted view + validation queries
-- ══════════════════════════════════════════════════════════════════


-- ─────────────────────────────────────────────────────────────────
-- SECTION 1: PREREQUISITE TABLES (if not already present)
-- ─────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS companies (
    company_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    industry     TEXT NOT NULL,
    city         TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS skills (
    skill_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_name   TEXT NOT NULL UNIQUE,
    category     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id    INTEGER NOT NULL REFERENCES companies(company_id),
    title         TEXT NOT NULL,
    role_type     TEXT NOT NULL,
    location      TEXT NOT NULL,
    posted_at     TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    salary_min    INTEGER,
    salary_max    INTEGER,
    openings      INTEGER NOT NULL DEFAULT 1
);

-- Skill thresholds per job posting
CREATE TABLE IF NOT EXISTS job_skill_thresholds (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL REFERENCES jobs(job_id),
    skill_id      INTEGER NOT NULL REFERENCES skills(skill_id),
    min_score     INTEGER NOT NULL CHECK(min_score BETWEEN 0 AND 100),
    is_mandatory  INTEGER NOT NULL DEFAULT 1,
    UNIQUE(job_id, skill_id)
);


-- ─────────────────────────────────────────────────────────────────
-- SECTION 2: JOB_POST_EVENTS — Event Log Table
--
-- PURPOSE: Append-only audit/instrumentation log. Every time a job
--          is posted (or updated / expired), one row is written here.
--          This decouples "what happened" from "current state" and
--          enables time-series supply analysis.
-- ─────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS job_post_events (
    event_id         INTEGER PRIMARY KEY AUTOINCREMENT,

    -- Event classification
    event_type       TEXT NOT NULL DEFAULT 'job_posted',
    -- Allowed values: 'job_posted' | 'job_updated' | 'job_expired'

    -- Job snapshot at event time
    job_id           INTEGER NOT NULL REFERENCES jobs(job_id),
    company_id       INTEGER NOT NULL,
    title            TEXT NOT NULL,
    role_type        TEXT NOT NULL,
    location         TEXT NOT NULL,
    openings         INTEGER NOT NULL,

    -- Skill threshold snapshot
    skill_count      INTEGER NOT NULL DEFAULT 0,
    mandatory_skills TEXT,    -- JSON array: ["Python","SQL","Statistics"]
    optional_skills  TEXT,    -- JSON array: ["Power BI"]

    -- Compensation
    salary_min       INTEGER,
    salary_max       INTEGER,

    -- Timing
    posted_at        TEXT NOT NULL,
    expires_at       TEXT,
    recorded_at      TEXT NOT NULL DEFAULT (datetime('now')),

    -- Extensible metadata (full threshold details, source, etc.)
    event_metadata   TEXT      -- JSON blob
);

-- Performance indexes
CREATE INDEX IF NOT EXISTS idx_jpe_company    ON job_post_events(company_id);
CREATE INDEX IF NOT EXISTS idx_jpe_posted_at  ON job_post_events(posted_at);
CREATE INDEX IF NOT EXISTS idx_jpe_type       ON job_post_events(event_type);
CREATE INDEX IF NOT EXISTS idx_jpe_job_id     ON job_post_events(job_id);


-- ─────────────────────────────────────────────────────────────────
-- SECTION 3: JOBS_POSTED VIEW — Live Supply Dashboard
--
-- PURPOSE: Single source of truth for "what jobs are on the market".
--          Joins event log → jobs → companies. Computes listing_status
--          and salary_midpoint dynamically.
-- ─────────────────────────────────────────────────────────────────

CREATE VIEW IF NOT EXISTS jobs_posted AS
SELECT
    e.event_id,
    e.event_type,
    e.recorded_at,

    -- Job
    j.job_id,
    j.title,
    j.role_type,
    j.location,
    j.openings,
    j.is_active,

    -- Company
    c.company_id,
    c.name          AS company_name,
    c.industry,
    c.city          AS company_city,

    -- Compensation
    j.salary_min,
    j.salary_max,
    CASE
        WHEN j.salary_min IS NOT NULL AND j.salary_max IS NOT NULL
        THEN ROUND((j.salary_min + j.salary_max) / 2.0, 0)
        ELSE NULL
    END             AS salary_midpoint,

    -- Skill supply signal
    e.skill_count,
    e.mandatory_skills,
    e.optional_skills,

    -- Listing lifecycle
    j.posted_at,
    j.expires_at,
    CASE
        WHEN j.expires_at IS NULL            THEN 'open-ended'
        WHEN j.expires_at < datetime('now')  THEN 'expired'
        ELSE                                      'active'
    END             AS listing_status,

    CAST(julianday('now') - julianday(j.posted_at) AS INTEGER)
                    AS days_since_posted

FROM job_post_events e
JOIN jobs      j ON j.job_id     = e.job_id
JOIN companies c ON c.company_id = j.company_id
WHERE e.event_type = 'job_posted';


-- ─────────────────────────────────────────────────────────────────
-- SECTION 4: VALIDATION QUERIES
-- Run these after populating data to confirm event integrity.
-- Every query should return 0 rows (or the expected counts).
-- ─────────────────────────────────────────────────────────────────

-- V1: Jobs with no matching job_posted event (should be 0)
SELECT j.job_id, j.title AS orphaned_job
FROM jobs j
LEFT JOIN job_post_events e
       ON e.job_id = j.job_id AND e.event_type = 'job_posted'
WHERE e.event_id IS NULL;

-- V2: Jobs with duplicate job_posted events (should be 0)
SELECT job_id, COUNT(*) AS duplicate_count
FROM job_post_events
WHERE event_type = 'job_posted'
GROUP BY job_id
HAVING COUNT(*) > 1;

-- V3: skill_count mismatch between event and actual threshold rows (should be 0)
SELECT
    e.job_id,
    e.skill_count             AS event_skill_count,
    COUNT(jst.id)             AS actual_threshold_count
FROM job_post_events e
LEFT JOIN job_skill_thresholds jst ON jst.job_id = e.job_id
WHERE e.event_type = 'job_posted'
GROUP BY e.job_id
HAVING e.skill_count != COUNT(jst.id);

-- V4: Events where recorded_at < posted_at (time-travel, should be 0)
SELECT event_id, job_id, posted_at, recorded_at
FROM job_post_events
WHERE recorded_at < posted_at;

-- V5: company_id inconsistency between event and jobs table (should be 0)
SELECT e.event_id, e.job_id,
       e.company_id AS event_company,
       j.company_id AS job_company
FROM job_post_events e
JOIN jobs j ON j.job_id = e.job_id
WHERE e.company_id != j.company_id;

-- V6: jobs_posted view row count = total job_posted events (should match)
SELECT
    (SELECT COUNT(*) FROM jobs_posted)                                   AS view_rows,
    (SELECT COUNT(*) FROM job_post_events WHERE event_type='job_posted') AS event_rows,
    CASE WHEN
        (SELECT COUNT(*) FROM jobs_posted) =
        (SELECT COUNT(*) FROM job_post_events WHERE event_type='job_posted')
    THEN 'MATCH ✅' ELSE 'MISMATCH ❌' END                               AS status;


-- ─────────────────────────────────────────────────────────────────
-- SECTION 5: SUPPLY ANALYTICS QUERIES (using jobs_posted view)
-- ─────────────────────────────────────────────────────────────────

-- A) Overall supply summary
SELECT
    COUNT(*)           AS total_jobs,
    SUM(openings)      AS total_openings,
    SUM(CASE WHEN listing_status='active'  THEN 1 ELSE 0 END) AS active,
    SUM(CASE WHEN listing_status='expired' THEN 1 ELSE 0 END) AS expired
FROM jobs_posted;

-- B) Jobs by role type
SELECT role_type,
       COUNT(*)       AS job_count,
       SUM(openings)  AS openings
FROM jobs_posted
GROUP BY role_type
ORDER BY job_count DESC;

-- C) Jobs by industry
SELECT industry,
       COUNT(*)       AS job_count,
       SUM(openings)  AS total_openings
FROM jobs_posted
GROUP BY industry
ORDER BY job_count DESC;

-- D) Average salary midpoint for full-time roles
SELECT
    ROUND(AVG(salary_midpoint), 0)  AS avg_midpoint_inr,
    MIN(salary_midpoint)            AS min_midpoint_inr,
    MAX(salary_midpoint)            AS max_midpoint_inr
FROM jobs_posted
WHERE role_type = 'Full-time'
  AND salary_midpoint IS NOT NULL;

-- E) Weekly posting trend (job supply over time)
SELECT
    strftime('%Y-W%W', posted_at)  AS week,
    COUNT(*)                       AS jobs_posted,
    SUM(openings)                  AS openings_posted
FROM jobs_posted
GROUP BY week
ORDER BY week;

-- F) Jobs with highest skill bar (most mandatory thresholds)
SELECT title, company_name, skill_count, mandatory_skills
FROM jobs_posted
ORDER BY skill_count DESC
LIMIT 10;
