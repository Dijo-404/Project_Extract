"""
CLI entry point for the Text-to-SQL system.
Run with:  python -m text2sql.cli
"""

import sys
import json

from tabulate import tabulate

from text2sql.graph import run_query
from text2sql.schema_loader import load_full_schema
from text2sql.semantic_layer import build_value_index
from text2sql.query_cache import save_successful_query


BANNER = """
+------------------------------------------------------------+
|          Text-to-SQL  Multi-Agent System                   |
|                                                            |
|  Ask questions in plain English about the Bloom database.  |
|  Type 'quit' or 'exit' to leave.                           |
|  Type 'refresh' to rebuild schema/value caches.            |
+------------------------------------------------------------+
"""


def _display_results(state: dict) -> None:
    """Pretty-print the final results."""
    results = state.get("results")
    error = state.get("error")

    if error:
        print(f"\n[ERROR] Final error (after retries): {error}")
        return

    if results is None:
        print("\n[WARN] No results returned.")
        return

    row_count = state.get("row_count", len(results))
    columns = state.get("columns", [])

    if not results:
        print(f"\n[RESULT] Query returned 0 rows.")
        return

    # Truncate long values for display
    display_rows = []
    for row in results[:30]:  # Show max 30 rows in CLI
        display_row = {}
        for k, v in row.items():
            s = str(v) if v is not None else "NULL"
            display_row[k] = s[:60] + "..." if len(s) > 60 else s
        display_rows.append(display_row)

    print(f"\n[RESULT] {row_count} row(s):\n")
    print(tabulate(display_rows, headers="keys", tablefmt="rounded_outline"))

    if row_count > 30:
        print(f"\n  ... and {row_count - 30} more rows (showing first 30)")


def _initialize():
    """Load schema and build semantic index on startup."""
    print("[INIT] Loading database schema...")
    load_full_schema()
    print("[INIT] Schema loaded.\n")

    print("[INIT] Building semantic value index...")
    build_value_index()
    print("[INIT] Value index ready.\n")


def main():
    """Interactive CLI loop."""
    print(BANNER)

    try:
        _initialize()
    except Exception as e:
        print(f"[ERROR] Initialization failed: {e}")
        print("   Check your database connection and Ollama server.")
        sys.exit(1)

    while True:
        try:
            question = input("\n> Your question: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break

        if not question:
            continue

        if question.lower() in ("quit", "exit", "q"):
            print("Bye!")
            break

        if question.lower() == "refresh":
            print("[REFRESH] Rebuilding caches...")
            load_full_schema(force_refresh=True)
            build_value_index(force_refresh=True)
            print("[REFRESH] Caches refreshed.")
            continue

        print(f"\n{'=' * 60}")
        print(f"Processing: \"{question}\"")
        print(f"{'=' * 60}")

        try:
            state = run_query(question)
            _display_results(state)

            # Cache successful queries for future few-shot examples
            if state.get("results") is not None and not state.get("error"):
                row_count = state.get("row_count", 0)
                sql = state.get("sql_query", "")
                if sql and row_count > 0:
                    save_successful_query(question, sql, row_count)

            # Show the generated SQL for reference
            sql = state.get("sql_query", "")
            if sql:
                print(f"\n[SQL]\n{sql}")
        except Exception as e:
            print(f"\n[ERROR] Pipeline error: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()
