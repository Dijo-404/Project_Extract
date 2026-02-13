"""
Node B: Entity Resolver — Takes filter terms from the planner and resolves
them to actual database values using semantic similarity search.

This is THE critical step. Without it, the LLM would guess
WHERE occupation = 'police' which returns 0 results.

After resolving values, this node also enriches `relevant_tables`
with any tables discovered during semantic search (e.g., if the
user said "student" and the resolver found it in host.roles.name,
then host.roles gets added so the Generator sees its schema).
"""

import json

from text2sql.semantic_layer import search_values
from text2sql.schema_loader import load_full_schema


def resolver_node(state: dict) -> dict:
    """
    Resolve user terms to actual DB values via semantic search.
    Updates state with: resolved_values, relevant_tables (enriched).
    """
    plan = state.get("plan", "{}")
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except json.JSONDecodeError:
            return {"resolved_values": {}}

    filter_terms = plan.get("filter_terms", [])
    if not filter_terms:
        print("[Resolver] No filter terms to resolve.")
        return {"resolved_values": {}}

    resolved = {}
    discovered_tables: set[str] = set()

    for term_info in filter_terms:
        user_term = term_info.get("user_term", "")
        likely_column = term_info.get("likely_column")

        if not user_term:
            continue

        print(f"\n[Resolver] Searching for '{user_term}'", end="")
        if likely_column:
            print(f" in {likely_column}", end="")
        print("...")

        matches = search_values(
            query=user_term,
            column_key=likely_column,
        )

        if matches:
            # Group matches by column
            column_matches = {}
            for m in matches:
                col = m["column"]
                if col not in column_matches:
                    column_matches[col] = []
                column_matches[col].append({"value": m["value"], "score": m["score"]})

                # Extract the source table (e.g., "host.roles.name" → "host.roles")
                parts = col.rsplit(".", 1)
                if len(parts) == 2:
                    discovered_tables.add(parts[0])

            resolved[user_term] = {
                "matches": column_matches,
                "best_values": [m["value"] for m in matches[:5]],
            }

            # Pretty-print results
            for col, vals in column_matches.items():
                for v in vals:
                    print(f"    -> {v['value']} (score: {v['score']:.4f}) [{col}]")
        else:
            resolved[user_term] = {"matches": {}, "best_values": []}
            print(f"    [!] No similar values found for '{user_term}'")

    # Enrich relevant_tables with tables discovered from semantic search
    current_tables = list(state.get("relevant_tables", []))
    new_tables = discovered_tables - set(current_tables)

    if new_tables:
        # Also find intermediate FK tables needed to join the new tables
        # back to the planner-selected tables
        fk_tables = _find_fk_bridge_tables(current_tables, new_tables)
        all_new = new_tables | fk_tables
        current_tables.extend(sorted(all_new))
        print(f"\n[Resolver] Enriched relevant_tables with: {sorted(all_new)}")

    return {
        "resolved_values": resolved,
        "relevant_tables": current_tables,
    }


def _find_fk_bridge_tables(
    existing_tables: list[str], new_tables: set[str]
) -> set[str]:
    """
    Find intermediate tables needed to JOIN new_tables to existing_tables
    by walking the FK graph one hop. Returns any bridge tables found.
    """
    try:
        schema_data = load_full_schema()
    except Exception:
        return set()

    fk_edges = schema_data.get("foreign_keys", [])
    bridge_tables: set[str] = set()

    # Build adjacency: table → set of directly connected tables
    adjacency: dict[str, set[str]] = {}
    for fk in fk_edges:
        from_table = fk["from"].rsplit(".", 1)[0]  # "schema.table.col" → "schema.table"
        to_table = fk["to"].rsplit(".", 1)[0]
        adjacency.setdefault(from_table, set()).add(to_table)
        adjacency.setdefault(to_table, set()).add(from_table)

    all_existing = set(existing_tables)

    for new_t in new_tables:
        # Check if any existing table is directly connected
        neighbors = adjacency.get(new_t, set())
        if neighbors & all_existing:
            continue  # Direct FK exists, no bridge needed

        # Look for a bridge: existing ← bridge → new
        for neighbor in neighbors:
            neighbor_neighbors = adjacency.get(neighbor, set())
            if neighbor_neighbors & all_existing:
                bridge_tables.add(neighbor)
                break  # One bridge is enough

    return bridge_tables
