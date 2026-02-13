"""
Read-only database connection manager.
All queries run through here to enforce safety.
"""

import psycopg2
import psycopg2.extras

from text2sql import config


def get_connection():
    """Return a new psycopg2 connection to the target database."""
    return psycopg2.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        sslmode=config.DB_SSLMODE,
        connect_timeout=15,
    )


def execute_query(sql: str, params=None) -> list[dict]:
    """Execute a SELECT query and return results as a list of dicts."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(r) for r in rows]
    finally:
        conn.close()


def execute_readonly(sql: str) -> dict:
    """
    Execute SQL inside a transaction that always rolls back.
    Used by the validator node to test SQL without side effects.
    Returns {"success": True, "rows": [...], "columns": [...]}
    or     {"success": False, "error": "..."}
    """
    # Hard failsafe: block any non-SELECT statements
    blocked = _check_dangerous_sql(sql)
    if blocked:
        return {"success": False, "error": blocked}
    conn = get_connection()
    try:
        conn.autocommit = False
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql)
            columns = [desc[0] for desc in cur.description] if cur.description else []
            rows = cur.fetchall()
            return {
                "success": True,
                "rows": [dict(r) for r in rows],
                "columns": columns,
                "row_count": len(rows),
            }
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        conn.rollback()
        conn.close()


def _check_dangerous_sql(sql: str) -> str | None:
    """
    Check if SQL contains any data-modifying or destructive statements.
    Returns an error message if blocked, None if safe.
    """
    BLOCKED_KEYWORDS = [
        "DELETE", "UPDATE", "INSERT", "DROP", "ALTER",
        "TRUNCATE", "CREATE", "GRANT", "REVOKE", "EXEC",
    ]
    # Normalize: strip comments and check first meaningful keyword
    cleaned = sql.strip().upper()
    # Remove leading comments
    while cleaned.startswith("--"):
        cleaned = cleaned.split("\n", 1)[-1].strip()

    for keyword in BLOCKED_KEYWORDS:
        if cleaned.startswith(keyword):
            return f"BLOCKED: {keyword} statements are not allowed. This system only supports SELECT queries."

    # Also scan the full query for dangerous subqueries / CTEs
    import re
    for keyword in BLOCKED_KEYWORDS:
        pattern = rf'\b{keyword}\b'
        if re.search(pattern, cleaned):
            # Allow DELETE only inside WHERE clauses like is_deleted
            if keyword == "DELETE" and not re.search(r'\bDELETE\s+FROM\b', cleaned):
                continue
            if keyword in ("CREATE", "ALTER", "DROP", "TRUNCATE", "GRANT", "REVOKE", "EXEC"):
                return f"BLOCKED: SQL contains '{keyword}' which is not allowed."
            if keyword in ("INSERT", "UPDATE"):
                return f"BLOCKED: {keyword} statements are not allowed. This system only supports SELECT queries."

    return None


def fetch_distinct_values(schema: str, table: str, column: str) -> list[str]:
    """Fetch all distinct non-null values from a specific column."""
    sql = f'SELECT DISTINCT "{column}" FROM "{schema}"."{table}" WHERE "{column}" IS NOT NULL ORDER BY "{column}"'
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()

