"""
Node A: Planner — Analyzes the natural language question, selects relevant
tables, and identifies terms that need semantic resolution.
"""

import json

from langchain_ollama import ChatOllama

from text2sql import config
from text2sql.prompts import PLANNER_SYSTEM, PLANNER_USER
from text2sql.schema_loader import load_full_schema, get_table_list_description


def planner_node(state: dict) -> dict:
    """
    Analyze the user's question and produce a structured query plan.
    Updates state with: plan, relevant_tables, filter_terms.
    """
    schema_data = load_full_schema()

    # Build prioritized table descriptions for the planner
    described_lines = []
    other_lines = []
    all_tables = sorted(schema_data["tables"].keys())

    for table_name in all_tables:
        desc = config.TABLE_DESCRIPTIONS.get(table_name)
        if desc:
            described_lines.append(f"  {table_name}: {desc}")
        else:
            # Compact: just table name + column names (skip audit columns)
            info = schema_data["tables"][table_name]
            skip = {"created_at", "created_by", "modified_at", "modified_by",
                    "deleted_at", "deleted_by", "is_active", "is_deleted"}
            cols = [c["name"] for c in info["columns"] if c["name"] not in skip]
            other_lines.append(f"  {table_name}: {', '.join(cols)}")

    fk_list = "\n".join(
        f"  {fk['from']} -> {fk['to']}" for fk in schema_data["foreign_keys"]
    )

    system_prompt = PLANNER_SYSTEM.format(
        table_descriptions="\n".join(described_lines),
        other_tables="\n".join(other_lines),
        fk_list=fk_list,
    )
    user_prompt = PLANNER_USER.format(question=state["question"])

    llm = ChatOllama(
        model=config.PLANNER_MODEL,
        base_url=config.OLLAMA_BASE_URL,
        temperature=0.1,
        timeout=config.LLM_TIMEOUT,
    )

    print("\n[Planner] Analyzing question...")
    try:
        response = llm.invoke([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ])
        raw_text = response.content.strip()
    except Exception as e:
        print(f"[Planner] LLM error: {e}")
        return {"plan": "{}", "relevant_tables": []}

    print(f"[Planner] Raw response:\n{raw_text}\n")

    # Parse JSON from response (handle markdown code blocks)
    plan = _extract_json(raw_text)

    return {
        "plan": json.dumps(plan, indent=2) if isinstance(plan, dict) else raw_text,
        "relevant_tables": plan.get("relevant_tables", []) if isinstance(plan, dict) else [],
    }


def _extract_json(text: str) -> dict:
    """Extract JSON from LLM response, handling markdown code blocks."""
    # Strip markdown code fences if present
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]

    # Find JSON object boundaries
    start = text.find("{")
    end = text.rfind("}") + 1
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end])
        except json.JSONDecodeError:
            pass

    return {"error": "Failed to parse plan", "raw": text}
