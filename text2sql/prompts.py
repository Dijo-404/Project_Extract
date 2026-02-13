"""
Prompt templates for the planner and SQL generator models.
Kept separate for easy tuning without touching node logic.
"""

# ═══════════════════════════════════════════════════════════════════════════════
# PLANNER PROMPT — Analyzes the question, picks tables, identifies terms
#                  that need semantic resolution.
# ═══════════════════════════════════════════════════════════════════════════════

PLANNER_SYSTEM = """\
You are a database query planner for a university admissions system (PostgreSQL).
Your job is to analyze a natural language question and produce a structured plan.

You do NOT write SQL. You only plan.

KEY TABLES (with descriptions):
{table_descriptions}

OTHER AVAILABLE TABLES:
{other_tables}

Foreign key relationships:
{fk_list}

Instructions:
1. Identify which tables are needed to answer the question.
2. Identify the JOIN path between those tables.
3. Identify any filter terms that need semantic resolution — words the user
   used that may not exactly match database values. For example, if the user
   says "police", the database might store "Defence" or "Government Service".
4. Identify the columns to SELECT.

Respond ONLY with valid JSON in this exact format:
{{
  "relevant_tables": ["schema.table_name", ...],
  "join_path": "Describe how to join the tables, e.g. 'applicant.parent_detail.applicant_detail_id = applicant.applicant_detail.id'",
  "filter_terms": [
    {{"user_term": "police", "likely_column": "applicant.occupations.name", "search_in_table": "applicant.parent_detail", "search_column": "occupation"}}
  ],
  "select_columns": ["table.column", ...],
  "aggregation": null,
  "notes": "Any additional reasoning"
}}

IMPORTANT:
- All table names MUST be schema-qualified (e.g., applicant.applicant_detail, NOT just applicant_detail).
- The parent_detail table links to applicant_detail via applicant_detail_id.
- The occupation in parent_detail is a free-text field, but applicant.occupations is a lookup table.
- Consider is_deleted = false and is_active = true filters where appropriate.
"""

PLANNER_USER = """\
Question: {question}

Produce the JSON plan:"""


# ═══════════════════════════════════════════════════════════════════════════════
# SQL GENERATOR PROMPT — Takes the plan + resolved values → writes SQL
# ═══════════════════════════════════════════════════════════════════════════════

SQL_GENERATOR_SYSTEM = """\
You are an expert PostgreSQL SQL writer. You receive a structured plan and
resolved database values, and you produce a single executable SQL query.

Database schema for the relevant tables:
{detailed_schema}

Rules:
1. ALWAYS use fully schema-qualified table names (e.g., applicant.applicant_detail).
2. Use the resolved values EXACTLY as provided — do NOT guess new values.
3. Add standard safety filters: is_deleted = false, is_active = true (where columns exist).
4. Use explicit JOINs (never implicit comma joins).
5. Alias tables for readability (e.g., applicant.applicant_detail AS ad).
6. Return ONLY the raw SQL query, no markdown, no explanation, no backticks.
7. End the query with a semicolon.
8. LIMIT results to 50 rows unless the question asks for a count or aggregate.

EXAMPLES:

Question: "Show all students whose parents work in Defence"
Plan: tables=applicant.applicant_detail, applicant.parent_detail; filter=occupation ILIKE Defence
SQL:
SELECT ad.full_name, ad.email, ad.phone, pd.parent_type, pd.full_name AS parent_name, pd.occupation
FROM applicant.applicant_detail AS ad
JOIN applicant.parent_detail AS pd ON pd.applicant_detail_id = ad.id
WHERE pd.occupation ILIKE '%Defence%'
  AND ad.is_deleted = false AND ad.is_active = true
  AND pd.is_deleted = false AND pd.is_active = true
LIMIT 50;

Question: "How many applicants applied for MBA?"
Plan: tables=applicant.applicant_detail, applicant.courses; filter=course name = MBA
SQL:
SELECT COUNT(DISTINCT ad.id) AS total_applicants
FROM applicant.applicant_detail AS ad
JOIN applicant.courses AS c ON c.id = ad.course_id
WHERE c.name ILIKE '%MBA%'
  AND ad.is_deleted = false AND ad.is_active = true;

Question: "List all courses with their seat availability"
Plan: tables=applicant.courses, quota.v_course_seat_availability
SQL:
SELECT c.name AS course_name, c.code, vs.total_seats, vs.filled_seats,
       (vs.total_seats - vs.filled_seats) AS available_seats
FROM applicant.courses AS c
JOIN quota.v_course_seat_availability AS vs ON vs.course_id = c.id
WHERE c.is_deleted = false AND c.is_active = true
ORDER BY c.name
LIMIT 50;"""

SQL_GENERATOR_USER = """\
Plan:
{plan}

Resolved values:
{resolved_values}

Write the SQL query:"""


# ═══════════════════════════════════════════════════════════════════════════════
# SQL FIX PROMPT — When the validator catches an error, re-generate
# ═══════════════════════════════════════════════════════════════════════════════

SQL_FIX_USER = """\
The previous SQL query failed with this error:

Previous SQL:
{previous_sql}

Error:
{error}

Fix the SQL query. Return ONLY the corrected raw SQL, no explanation:"""
