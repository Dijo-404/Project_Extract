"""
Node B: Entity Resolver — Takes filter terms from the planner and resolves
them to actual database values using semantic similarity search.

This is THE critical step. Without it, the LLM would guess
WHERE occupation = 'police' which returns 0 results.
"""

import json

from text2sql.semantic_layer import search_values


def resolver_node(state: dict) -> dict:
    """
    Resolve user terms to actual DB values via semantic search.
    Updates state with: resolved_values.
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

    return {"resolved_values": resolved}
