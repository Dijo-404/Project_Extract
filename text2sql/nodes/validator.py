"""
Node D: Validator — Executes the generated SQL in a safe rolled-back
transaction. If it fails, feeds the error back to the generator for retry.
"""

from text2sql.db import execute_readonly


def validator_node(state: dict) -> dict:
    """
    Execute the SQL and validate the result.
    On success: stores results in state.
    On failure: stores the error for the retry loop.
    """
    sql = state.get("sql_query", "")
    if not sql:
        return {"error": "No SQL query to validate", "results": None}

    print("[Validator] Executing SQL...")
    result = execute_readonly(sql)

    if result["success"]:
        row_count = result["row_count"]
        print(f"[Validator] Success -- {row_count} row(s) returned.")
        return {
            "results": result["rows"],
            "columns": result["columns"],
            "row_count": row_count,
            "error": None,
        }
    else:
        print(f"[Validator] SQL Error: {result['error']}")
        return {
            "error": result["error"],
            "results": None,
        }
