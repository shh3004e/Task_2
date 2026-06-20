"""
PlaceMux — Phase 2 · Task 2: Job Posting with Skill Thresholds
Data Analyst · Job-Supply Instrumentation

Deliverables:
  1. job_post_events table — every job posting logged with full context
  2. jobs_posted VIEW — live job-supply dashboard view
  3. Validation report — event integrity checks
"""

import sqlite3
import json
import random
from datetime import datetime, timedelta

DB_PATH = "/home/claude/placemux.db"

# ─────────────────────────────────────────────
# 1. SCHEMA
# ─────────────────────────────────────────────

SCHEMA_SQL = """
-- ── Core domain tables ─────────────────────────────────────────────────────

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
    category     TEXT NOT NULL   -- e.g. 'Programming', 'Analytics', 'Soft'
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id    INTEGER NOT NULL REFERENCES companies(company_id),
    title         TEXT NOT NULL,
    role_type     TEXT NOT NULL,   -- 'Full-time' | 'Internship' | 'Contract'
    location      TEXT NOT NULL,
    posted_at     TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    salary_min    INTEGER,
    salary_max    INTEGER,
    openings      INTEGER NOT NULL DEFAULT 1
);

-- Skill thresholds per job (min score out of 100 required)
CREATE TABLE IF NOT EXISTS job_skill_thresholds (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL REFERENCES jobs(job_id),
    skill_id      INTEGER NOT NULL REFERENCES skills(skill_id),
    min_score     INTEGER NOT NULL CHECK(min_score BETWEEN 0 AND 100),
    is_mandatory  INTEGER NOT NULL DEFAULT 1,
    UNIQUE(job_id, skill_id)
);

-- ── Event log ──────────────────────────────────────────────────────────────
-- Append-only. Every job-post action is recorded here.

CREATE TABLE IF NOT EXISTS job_post_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type    TEXT NOT NULL DEFAULT 'job_posted',   -- 'job_posted' | 'job_updated' | 'job_expired'
    job_id        INTEGER NOT NULL REFERENCES jobs(job_id),
    company_id    INTEGER NOT NULL,
    title         TEXT NOT NULL,
    role_type     TEXT NOT NULL,
    location      TEXT NOT NULL,
    openings      INTEGER NOT NULL,
    skill_count   INTEGER NOT NULL DEFAULT 0,   -- # thresholds attached at post time
    mandatory_skills TEXT,                       -- JSON array of skill names
    optional_skills  TEXT,                       -- JSON array of skill names
    salary_min    INTEGER,
    salary_max    INTEGER,
    posted_at     TEXT NOT NULL,
    expires_at    TEXT,
    recorded_at   TEXT NOT NULL DEFAULT (datetime('now')),
    event_metadata TEXT                          -- JSON blob for any extra context
);

CREATE INDEX IF NOT EXISTS idx_jpe_company   ON job_post_events(company_id);
CREATE INDEX IF NOT EXISTS idx_jpe_posted_at ON job_post_events(posted_at);
CREATE INDEX IF NOT EXISTS idx_jpe_type      ON job_post_events(event_type);
CREATE INDEX IF NOT EXISTS idx_jpe_job_id    ON job_post_events(job_id);

-- ── Jobs-posted VIEW ───────────────────────────────────────────────────────
-- Live view joining events + jobs + companies for supply analytics

CREATE VIEW IF NOT EXISTS jobs_posted AS
SELECT
    e.event_id,
    e.event_type,
    e.recorded_at,
    j.job_id,
    c.company_id,
    c.name                                  AS company_name,
    c.industry,
    c.city                                  AS company_city,
    j.title,
    j.role_type,
    j.location,
    j.openings,
    j.is_active,
    j.salary_min,
    j.salary_max,
    CASE
        WHEN j.salary_min IS NOT NULL AND j.salary_max IS NOT NULL
        THEN ROUND((j.salary_min + j.salary_max) / 2.0, 0)
        ELSE NULL
    END                                     AS salary_midpoint,
    e.skill_count,
    e.mandatory_skills,
    e.optional_skills,
    j.posted_at,
    j.expires_at,
    CASE
        WHEN j.expires_at IS NULL THEN 'open-ended'
        WHEN j.expires_at < datetime('now') THEN 'expired'
        ELSE 'active'
    END                                     AS listing_status,
    CAST(
        julianday('now') - julianday(j.posted_at)
    AS INTEGER)                             AS days_since_posted
FROM job_post_events e
JOIN jobs j         ON j.job_id    = e.job_id
JOIN companies c    ON c.company_id = j.company_id
WHERE e.event_type = 'job_posted';
"""

# ─────────────────────────────────────────────
# 2. SEED DATA
# ─────────────────────────────────────────────

COMPANIES = [
    ("Infosys",        "IT Services",   "Bengaluru"),
    ("Wipro",          "IT Services",   "Hyderabad"),
    ("Zepto",          "E-commerce",    "Mumbai"),
    ("Razorpay",       "Fintech",       "Bengaluru"),
    ("Meesho",         "E-commerce",    "Bengaluru"),
    ("Delhivery",      "Logistics",     "Gurugram"),
    ("upGrad",         "EdTech",        "Mumbai"),
    ("PhonePe",        "Fintech",       "Bengaluru"),
    ("Swiggy",         "Food-Tech",     "Bengaluru"),
    ("CRED",           "Fintech",       "Bengaluru"),
]

SKILLS_DATA = [
    # (name, category)
    ("Python",           "Programming"),
    ("SQL",              "Analytics"),
    ("Machine Learning", "Data Science"),
    ("Excel",            "Analytics"),
    ("Power BI",         "Analytics"),
    ("Tableau",          "Analytics"),
    ("Statistics",       "Data Science"),
    ("Communication",    "Soft"),
    ("Problem Solving",  "Soft"),
    ("Java",             "Programming"),
    ("JavaScript",       "Programming"),
    ("React",            "Programming"),
    ("Data Wrangling",   "Analytics"),
    ("A/B Testing",      "Data Science"),
    ("Git",              "Programming"),
]

JOB_TEMPLATES = [
    ("Data Analyst",              "Full-time",  400000, 900000,  2),
    ("Business Analyst",          "Full-time",  500000, 1100000, 1),
    ("Data Science Intern",       "Internship", None,   None,    3),
    ("ML Engineer",               "Full-time",  900000, 2000000, 1),
    ("Python Developer",          "Full-time",  600000, 1300000, 2),
    ("BI Developer",              "Full-time",  700000, 1400000, 1),
    ("Analytics Engineer",        "Full-time",  800000, 1600000, 2),
    ("Product Analyst",           "Full-time",  600000, 1200000, 1),
    ("Junior Data Analyst",       "Full-time",  300000, 600000,  3),
    ("Data Engineering Intern",   "Internship", None,   None,    2),
    ("Data Scientist",            "Full-time",  1000000, 2200000, 1),
    ("SQL Analyst",               "Contract",   500000, 900000,  1),
]

# Skills typically required per role (skill_name, min_score, is_mandatory)
ROLE_SKILL_MAP = {
    "Data Analyst":            [("SQL",60,1),("Python",55,1),("Excel",50,1),("Statistics",50,0)],
    "Business Analyst":        [("Excel",65,1),("Communication",70,1),("SQL",50,0),("Power BI",55,0)],
    "Data Science Intern":     [("Python",50,1),("Statistics",45,1),("Machine Learning",40,0)],
    "ML Engineer":             [("Python",75,1),("Machine Learning",70,1),("Statistics",65,1),("Git",60,0)],
    "Python Developer":        [("Python",70,1),("Git",60,1),("Problem Solving",60,0)],
    "BI Developer":            [("Power BI",70,1),("Tableau",65,1),("SQL",60,1),("Excel",55,0)],
    "Analytics Engineer":      [("SQL",70,1),("Python",65,1),("Data Wrangling",65,1),("Git",55,0)],
    "Product Analyst":         [("SQL",60,1),("A/B Testing",60,1),("Communication",65,1),("Excel",50,0)],
    "Junior Data Analyst":     [("SQL",50,1),("Excel",55,1),("Communication",55,0)],
    "Data Engineering Intern": [("Python",45,1),("SQL",45,1),("Git",40,0)],
    "Data Scientist":          [("Python",75,1),("Machine Learning",75,1),("Statistics",70,1),("A/B Testing",60,0)],
    "SQL Analyst":             [("SQL",70,1),("Excel",60,1),("Data Wrangling",55,0)],
}

LOCATIONS = ["Bengaluru", "Mumbai", "Hyderabad", "Pune", "Remote", "Delhi NCR", "Chennai"]

# ─────────────────────────────────────────────
# 3. EVENT TRIGGER (Python function acting as DB trigger)
# ─────────────────────────────────────────────

def fire_job_post_event(conn: sqlite3.Connection, job_id: int, event_type: str = "job_posted"):
    """
    Reads the newly inserted job + its skill thresholds and appends
    a row to job_post_events. Called immediately after inserting into jobs.
    """
    cur = conn.cursor()
    job = cur.execute("""
        SELECT j.job_id, j.company_id, j.title, j.role_type, j.location,
               j.openings, j.salary_min, j.salary_max, j.posted_at, j.expires_at
        FROM jobs j WHERE j.job_id = ?
    """, (job_id,)).fetchone()

    if not job:
        raise ValueError(f"job_id {job_id} not found")

    thresholds = cur.execute("""
        SELECT s.skill_name, jst.min_score, jst.is_mandatory
        FROM job_skill_thresholds jst
        JOIN skills s ON s.skill_id = jst.skill_id
        WHERE jst.job_id = ?
    """, (job_id,)).fetchall()

    mandatory = [r[0] for r in thresholds if r[2] == 1]
    optional  = [r[0] for r in thresholds if r[2] == 0]

    metadata = {
        "thresholds": [
            {"skill": r[0], "min_score": r[1], "mandatory": bool(r[2])}
            for r in thresholds
        ]
    }

    cur.execute("""
        INSERT INTO job_post_events
            (event_type, job_id, company_id, title, role_type, location,
             openings, skill_count, mandatory_skills, optional_skills,
             salary_min, salary_max, posted_at, expires_at, event_metadata)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        event_type,
        job[0], job[1], job[2], job[3], job[4],
        job[5],
        len(thresholds),
        json.dumps(mandatory),
        json.dumps(optional),
        job[6], job[7], job[8], job[9],
        json.dumps(metadata)
    ))
    conn.commit()
    return cur.lastrowid


# ─────────────────────────────────────────────
# 4. BUILD DATABASE
# ─────────────────────────────────────────────

def build_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    # Schema
    conn.executescript(SCHEMA_SQL)

    # Companies
    conn.executemany(
        "INSERT OR IGNORE INTO companies (name, industry, city) VALUES (?,?,?)",
        COMPANIES
    )

    # Skills
    conn.executemany(
        "INSERT OR IGNORE INTO skills (skill_name, category) VALUES (?,?)",
        SKILLS_DATA
    )
    conn.commit()

    # Skill name → id map
    skill_map = {r["skill_name"]: r["skill_id"]
                 for r in conn.execute("SELECT skill_id, skill_name FROM skills")}

    # Company id list
    company_ids = [r["company_id"] for r in conn.execute("SELECT company_id FROM companies")]

    # Generate 30 jobs spread across past 60 days
    random.seed(42)
    base_date = datetime.now() - timedelta(days=60)

    jobs_inserted = 0
    for i in range(30):
        title, role_type, sal_min, sal_max, openings = random.choice(JOB_TEMPLATES)
        company_id = random.choice(company_ids)
        location   = random.choice(LOCATIONS)
        posted_at  = base_date + timedelta(days=random.randint(0, 58))
        expires_at = posted_at + timedelta(days=random.choice([30, 45, 60, None or 90]))
        is_active  = 1 if expires_at.date() >= datetime.now().date() else 0

        cur = conn.execute("""
            INSERT INTO jobs (company_id, title, role_type, location, posted_at,
                              expires_at, is_active, salary_min, salary_max, openings)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            company_id, title, role_type, location,
            posted_at.strftime("%Y-%m-%d %H:%M:%S"),
            expires_at.strftime("%Y-%m-%d %H:%M:%S"),
            is_active, sal_min, sal_max, openings
        ))
        job_id = cur.lastrowid

        # Attach skill thresholds
        skill_reqs = ROLE_SKILL_MAP.get(title, [])
        for skill_name, min_score, is_mandatory in skill_reqs:
            sid = skill_map.get(skill_name)
            if sid:
                conn.execute("""
                    INSERT OR IGNORE INTO job_skill_thresholds
                        (job_id, skill_id, min_score, is_mandatory)
                    VALUES (?,?,?,?)
                """, (job_id, sid, min_score, is_mandatory))

        conn.commit()

        # Fire event
        fire_job_post_event(conn, job_id, "job_posted")
        jobs_inserted += 1

    print(f"✅ Schema created")
    print(f"✅ {len(COMPANIES)} companies seeded")
    print(f"✅ {len(SKILLS_DATA)} skills seeded")
    print(f"✅ {jobs_inserted} jobs inserted with skill thresholds")
    return conn


# ─────────────────────────────────────────────
# 5. VALIDATION
# ─────────────────────────────────────────────

def validate(conn):
    print("\n" + "="*60)
    print("  JOB-POST EVENT VALIDATION REPORT")
    print("="*60)

    checks = []

    # V1: Every job has a matching event
    r = conn.execute("""
        SELECT COUNT(*) FROM jobs j
        LEFT JOIN job_post_events e ON e.job_id = j.job_id AND e.event_type = 'job_posted'
        WHERE e.event_id IS NULL
    """).fetchone()[0]
    checks.append(("Every job has a job_posted event", r == 0, f"{r} jobs missing event"))

    # V2: No duplicate job_posted events per job
    r = conn.execute("""
        SELECT COUNT(*) FROM (
            SELECT job_id, COUNT(*) AS cnt
            FROM job_post_events WHERE event_type = 'job_posted'
            GROUP BY job_id HAVING cnt > 1
        )
    """).fetchone()[0]
    checks.append(("No duplicate job_posted events", r == 0, f"{r} jobs with duplicates"))

    # V3: skill_count in event matches actual threshold rows
    r = conn.execute("""
        SELECT COUNT(*) FROM (
            SELECT e.job_id, e.skill_count,
                   COUNT(jst.id) AS actual_count
            FROM job_post_events e
            LEFT JOIN job_skill_thresholds jst ON jst.job_id = e.job_id
            WHERE e.event_type = 'job_posted'
            GROUP BY e.job_id
            HAVING e.skill_count != actual_count
        )
    """).fetchone()[0]
    checks.append(("skill_count in event matches threshold rows", r == 0, f"{r} mismatches"))

    # V4: mandatory_skills JSON is valid
    bad_json = 0
    for row in conn.execute("SELECT event_id, mandatory_skills FROM job_post_events"):
        try:
            json.loads(row[1] or "[]")
        except Exception:
            bad_json += 1
    checks.append(("mandatory_skills is valid JSON in all events", bad_json == 0,
                   f"{bad_json} rows with invalid JSON"))

    # V5: event company_id matches job company_id
    r = conn.execute("""
        SELECT COUNT(*) FROM job_post_events e
        JOIN jobs j ON j.job_id = e.job_id
        WHERE e.company_id != j.company_id
    """).fetchone()[0]
    checks.append(("company_id consistent between event and jobs table", r == 0,
                   f"{r} mismatches"))

    # V6: recorded_at >= posted_at (event was logged after posting)
    r = conn.execute("""
        SELECT COUNT(*) FROM job_post_events
        WHERE recorded_at < posted_at
    """).fetchone()[0]
    checks.append(("All events recorded_at >= posted_at", r == 0,
                   f"{r} events with inverted timestamps"))

    # V7: jobs_posted view row count = event count
    view_cnt  = conn.execute("SELECT COUNT(*) FROM jobs_posted").fetchone()[0]
    event_cnt = conn.execute("SELECT COUNT(*) FROM job_post_events WHERE event_type='job_posted'").fetchone()[0]
    checks.append(("jobs_posted view row count = job_posted events", view_cnt == event_cnt,
                   f"view={view_cnt}, events={event_cnt}"))

    passed = sum(1 for _, ok, _ in checks if ok)
    for label, ok, detail in checks:
        status = "✅ PASS" if ok else "❌ FAIL"
        print(f"  {status}  {label}")
        if not ok:
            print(f"          └─ {detail}")

    print(f"\n  Result: {passed}/{len(checks)} checks passed")
    print("="*60)
    return passed == len(checks)


# ─────────────────────────────────────────────
# 6. SUPPLY ANALYTICS FROM THE VIEW
# ─────────────────────────────────────────────

def supply_analytics(conn):
    print("\n" + "="*60)
    print("  JOBS-POSTED VIEW — LIVE SUPPLY SNAPSHOT")
    print("="*60)

    # Total supply
    total = conn.execute("SELECT COUNT(*) FROM jobs_posted").fetchone()[0]
    active = conn.execute("SELECT COUNT(*) FROM jobs_posted WHERE listing_status='active'").fetchone()[0]
    expired = conn.execute("SELECT COUNT(*) FROM jobs_posted WHERE listing_status='expired'").fetchone()[0]
    total_openings = conn.execute("SELECT SUM(openings) FROM jobs_posted").fetchone()[0]

    print(f"\n  Total jobs posted  : {total}")
    print(f"  Active listings    : {active}")
    print(f"  Expired listings   : {expired}")
    print(f"  Total openings     : {total_openings}")

    # By role_type
    print("\n  ── By Role Type ──")
    for row in conn.execute("""
        SELECT role_type, COUNT(*) AS jobs, SUM(openings) AS openings
        FROM jobs_posted GROUP BY role_type ORDER BY jobs DESC
    """):
        print(f"  {row[0]:<20} {row[1]:>4} jobs  {row[2]:>5} openings")

    # By industry
    print("\n  ── By Industry ──")
    for row in conn.execute("""
        SELECT industry, COUNT(*) AS jobs, SUM(openings) AS openings
        FROM jobs_posted GROUP BY industry ORDER BY jobs DESC
    """):
        print(f"  {row[0]:<20} {row[1]:>4} jobs  {row[2]:>5} openings")

    # Top skills demanded (from mandatory_skills JSON)
    print("\n  ── Top 8 Mandatory Skills ──")
    skill_counts = {}
    for row in conn.execute("SELECT mandatory_skills FROM jobs_posted"):
        for s in json.loads(row[0] or "[]"):
            skill_counts[s] = skill_counts.get(s, 0) + 1
    for skill, cnt in sorted(skill_counts.items(), key=lambda x: -x[1])[:8]:
        print(f"  {skill:<22} required by {cnt:>3} jobs")

    # Salary range summary
    print("\n  ── Salary Midpoint (Full-time only) ──")
    row = conn.execute("""
        SELECT
            MIN(salary_midpoint), MAX(salary_midpoint),
            ROUND(AVG(salary_midpoint),0)
        FROM jobs_posted
        WHERE role_type='Full-time' AND salary_midpoint IS NOT NULL
    """).fetchone()
    if row[0]:
        print(f"  Min: ₹{row[0]:,.0f}  Max: ₹{row[1]:,.0f}  Avg: ₹{row[2]:,.0f}")

    # Weekly posting trend
    print("\n  ── Weekly Posting Trend ──")
    for row in conn.execute("""
        SELECT
            strftime('%Y-W%W', posted_at) AS week,
            COUNT(*) AS jobs_posted
        FROM jobs_posted
        GROUP BY week ORDER BY week
    """):
        bar = "█" * row[1]
        print(f"  {row[0]}  {bar} ({row[1]})")

    print("="*60)


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import os
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = build_db()
    all_passed = validate(conn)
    supply_analytics(conn)
    conn.close()

    print(f"\n  Database saved to: {DB_PATH}")
    print(f"  Validation: {'ALL CHECKS PASSED ✅' if all_passed else 'SOME CHECKS FAILED ❌'}")
