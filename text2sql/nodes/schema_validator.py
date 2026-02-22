"""
Node A.5: Schema Validator — Validates the planner's output against the
actual database schema. Strips hallucinated columns, validates tables,
and enriches the plan with column type information.

Inserted between Planner and Resolver in the pipeline.
"""

import json

from text2sql.schema_loader import load_full_schema


def schema_validator_node(state: dict) -> dict:
    """
    Validate the planner's output against the real schema.
    - Strips non-existent columns from select_columns and filter_terms
    - Validates referenced tables exist
    - Enriches state with column type hints for the generator
    """
    plan = state.get("plan", "{}")
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except json.JSONDecodeError:
            print("[SchemaValidator] Could not parse plan JSON.")
            return {}

    schema_data = load_full_schema()
    tables = schema_data.get("tables", {})

    # Build a lookup: "schema.table.column" -> column_type
    column_lookup: dict[str, str] = {}
    for table_name, info in tables.items():
        for col in info["columns"]:
            key = f"{table_name}.{col['name']}"
            column_lookup[key] = col["type"]

    # --- Validate relevant_tables ---
    relevant = plan.get("relevant_tables", [])
    valid_tables = []
    for t in relevant:
        if t in tables:
            valid_tables.append(t)
        else:
            print(f"[SchemaValidator] WARNING: table '{t}' does not exist, removing.")
    plan["relevant_tables"] = valid_tables

    # --- Validate select_columns ---
    valid_selects = []
    for col in plan.get("select_columns", []):
        if col in column_lookup:
            valid_selects.append(col)
        else:
            # Try fuzzy: maybe the planner wrote "applicant.applicant_detail.name"
            # but the real column is "full_name" or "first_name"
            parts = col.rsplit(".", 1)
            if len(parts) == 2:
                table, col_name = parts
                if table in tables:
                    real_cols = [c["name"] for c in tables[table]["columns"]]
                    # Check for partial matches
                    matches = [c for c in real_cols if col_name in c or c in col_name]
                    if matches:
                        fixed = f"{table}.{matches[0]}"
                        valid_selects.append(fixed)
                        print(f"[SchemaValidator] Fixed column: '{col}' -> '{fixed}'")
                        continue
            print(f"[SchemaValidator] WARNING: column '{col}' does not exist, removing.")
    plan["select_columns"] = valid_selects

    # --- Validate filter_terms ---
    valid_filters = []
    for term in plan.get("filter_terms", []):
        likely_col = term.get("likely_column", "")
        if likely_col and likely_col not in column_lookup:
            # Column doesn't exist — clear it so resolver searches globally
            print(f"[SchemaValidator] WARNING: filter column '{likely_col}' does not exist; "
                  f"will search globally for '{term.get('user_term', '')}'.")
            term["likely_column"] = None
        valid_filters.append(term)
    plan["filter_terms"] = valid_filters

    # --- Build column type hints for the generator ---
    type_hints = {}
    for t in valid_tables:
        if t in tables:
            for col in tables[t]["columns"]:
                key = f"{t}.{col['name']}"
                type_hints[key] = col["type"]

    print(f"[SchemaValidator] Validated: {len(valid_tables)} tables, "
          f"{len(valid_selects)} select columns, {len(valid_filters)} filters.")

    return {
        "plan": json.dumps(plan, indent=2),
        "relevant_tables": valid_tables,
        "column_type_hints": type_hints,
    }
