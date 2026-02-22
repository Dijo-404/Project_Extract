"""
Configuration for the Text-to-SQL multi-agent system.
All settings are centralized here for easy tuning.
"""

import os

# ── Database ────────────────────────────────────────────────────────────────
DB_HOST = os.getenv("T2SQL_DB_HOST", "34.100.166.10")
DB_PORT = int(os.getenv("T2SQL_DB_PORT", "5432"))
DB_NAME = os.getenv("T2SQL_DB_NAME", "bloom_dev_db")
DB_USER = os.getenv("T2SQL_DB_USER", "postgres_dev")
DB_PASSWORD = os.getenv("T2SQL_DB_PASSWORD", "L2MBS@PAlN0va$2026")
DB_SSLMODE = os.getenv("T2SQL_DB_SSLMODE", "require")

# Schemas to include in the semantic layer (skip internal/system schemas)
TARGET_SCHEMAS = ["applicant", "host", "quota", "staff"]

# ── Ollama / LLM ───────────────────────────────────────────────────────────
OLLAMA_BASE_URL = os.getenv("T2SQL_OLLAMA_URL", "http://localhost:11434")
PLANNER_MODEL = os.getenv("T2SQL_PLANNER_MODEL", "gpt-oss:latest")
SQL_MODEL = os.getenv("T2SQL_SQL_MODEL", "qwen2.5-coder:32b")

# ── Embeddings ──────────────────────────────────────────────────────────────
# Small, fast model — works on CPU, auto-detects GPU if available
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

# ── Pipeline ────────────────────────────────────────────────────────────────
MAX_RETRIES = 3                 # Max SQL generation retries on error
SEMANTIC_TOP_K = 5              # Top-K results from semantic value search
LLM_TIMEOUT = 180               # Seconds to wait for Ollama response (32b model needs more time)

_CACHE_DIR = os.path.join(os.path.dirname(__file__), ".cache")
SCHEMA_CACHE_PATH = os.path.join(_CACHE_DIR, "schema.json")
VALUE_INDEX_CACHE_PATH = os.path.join(_CACHE_DIR, "value_index.pkl")
QUERY_CACHE_PATH = os.path.join(_CACHE_DIR, "query_history.json")

# Human-readable descriptions for key tables. Helps the planner pick the
# right tables without reading all column lists.
TABLE_DESCRIPTIONS = {
    "applicant.applicant_detail": "Core student/applicant profiles: first_name, last_name, full_name, email, phone, DOB, gender (uuid FK), religion (uuid FK), category, blood_group, course_id, user_id (FK to host.users), status",
    "applicant.parent_detail": "Parent/guardian info linked to applicants: name, occupation (free-text), phone, employer, income. JOIN via applicant_detail_id",
    "applicant.applications": "Application submissions: form data, status (draft/submitted/reviewed), stage, completion percentage",
    "applicant.occupations": "Lookup table of occupation names (Agriculture, Business, Defence, Doctor, Engineer, Government Service, etc.)",
    "applicant.courses": "Available courses/programs: name, code, department, duration, fees",
    "applicant.programs": "Academic programs: name, code, level, duration, prerequisites",
    "applicant.categories": "Category classifications (General, OBC, SC, ST, etc.)",
    "applicant.religions": "Religion lookup values",
    "applicant.communities": "Community lookup values",
    "applicant.qualifications": "Educational qualifications: name, code, level (10th, 12th, UG, PG)",
    "applicant.academic_detail": "Academic history: school, board, year, percentage, grade",
    "applicant.address_detail": "Applicant addresses: street, city, district, state, pincode",
    "applicant.document_uploads": "Uploaded documents: type, file URL, verification status",
    "applicant.payment_transactions": "Payment records: amount, method, status, transaction ID",
    "applicant.genders": "Gender lookup table (id uuid, name varchar). applicant_detail.gender is a UUID FK to this table",
    "applicant.blood_groups": "Blood group lookup values",
    "applicant.states": "Indian states lookup",
    "applicant.districts": "District lookup values",
    "applicant.cities": "City lookup values",
    "host.users": "System users: email, first_name, last_name, role (varchar storing role NAME like 'Student', 'Faculty'), department_id. The 'role' column is TEXT, not a UUID FK",
    "host.roles": "Role definitions: id (uuid), name (varchar), description, is_default, hierarchy_level",
    "host.user_roles": "Junction table: user_id (uuid FK to users), role_id (uuid FK to roles), is_primary. Use for many-to-many user-role lookups",
    "host.institutions": "Institution/college details: name, code, address, contact",
    "quota.seats": "Seat allocation: course, category, total seats, filled seats",
    "quota.v_course_seat_availability": "VIEW: course-wise seat availability summary",
    "staff.staff_detail": "Staff profiles: name, department, designation, qualifications",
}

# Columns to index for semantic value resolution.
# Format: (schema, table, column)
INDEXED_COLUMNS = [
    ("applicant", "occupations", "name"),
    ("applicant", "categories", "name"),
    ("applicant", "religions", "name"),
    ("applicant", "communities", "name"),
    ("applicant", "courses", "name"),
    ("applicant", "programs", "name"),
    ("applicant", "genders", "name"),
    ("applicant", "blood_groups", "name"),
    ("applicant", "nationalities", "name"),
    ("applicant", "mother_tongues", "name"),
    ("applicant", "states", "name"),
    ("applicant", "cities", "name"),
    ("applicant", "districts", "name"),
    ("applicant", "education_boards", "name"),
    ("applicant", "universities", "name"),
    ("applicant", "branches", "name"),
    ("applicant", "qualifications", "name"),
    ("applicant", "relationship_types", "name"),
    ("applicant", "school_types", "name"),
    ("applicant", "titles", "name"),
    ("host", "roles", "name"),
    ("quota", "category_master", "name"),
]
