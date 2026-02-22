"""
Node C: SQL Generator — Takes the plan + resolved values and generates SQL
using the LLM. Also handles retry with error feedback and uses cached
successful queries as few-shot examples.
"""

import json

from langchain_ollama import ChatOllama

from text2sql import config
from text2sql.prompts import (
    SQL_GENERATOR_SYSTEM,
    SQL_GENERATOR_USER,
    SQL_FIX_SYSTEM,
    SQL_FIX_USER,
)
from text2sql.schema_loader import load_full_schema, get_detailed_schema
from text2sql.query_cache import get_few_shot_examples


def generator_node(state: dict) -> dict:
    """
    Generate a SQL query from the plan and resolved values.
    On retries (when state['error'] is set), sends the error for self-correction
    WITH full context (plan, resolved values, schema).
    """
    schema_data = load_full_schema()

    # Get detailed schema for the relevant tables (now includes resolver-enriched tables)
    relevant_tables = state.get("relevant_tables", [])
    detailed = get_detailed_schema(relevant_tables, schema_data)

    # Get cached few-shot examples for better SQL quality
    question = state.get("question", "")
    few_shot = get_few_shot_examples(question)

    llm = ChatOllama(
        model=config.SQL_MODEL,
        base_url=config.OLLAMA_BASE_URL,
        temperature=0.0,
        timeout=config.LLM_TIMEOUT,
    )

    # First attempt or retry?
    error = state.get("error")
    previous_sql = state.get("sql_query", "")

    if error and previous_sql:
        # RETRY: send error WITH full context so the LLM can actually fix it
        retries = state.get("retries", 0) + 1
        print(f"\n[Generator] Retry {retries}/{config.MAX_RETRIES} -- fixing SQL...")

        plan = state.get("plan", "")
        resolved = state.get("resolved_values", {})
        resolved_str = json.dumps(resolved, indent=2) if isinstance(resolved, dict) else str(resolved)

        system_prompt = SQL_FIX_SYSTEM.format(detailed_schema=detailed)
        user_prompt = SQL_FIX_USER.format(
            plan=plan,
            resolved_values=resolved_str,
            previous_sql=previous_sql,
            error=error,
        )
    else:
        retries = 0
        print("\n[Generator] Writing SQL...")
        plan = state.get("plan", "")
        resolved = state.get("resolved_values", {})
        resolved_str = json.dumps(resolved, indent=2) if isinstance(resolved, dict) else str(resolved)

        system_prompt = SQL_GENERATOR_SYSTEM.format(
            detailed_schema=detailed,
            few_shot_examples=few_shot if few_shot else "No previous examples available.",
        )
        user_prompt = SQL_GENERATOR_USER.format(
            plan=plan,
            resolved_values=resolved_str,
        )

    try:
        response = llm.invoke([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ])
        sql = _clean_sql(response.content.strip())
    except Exception as e:
        print(f"[Generator] LLM error: {e}")
        return {
            "sql_query": "",
            "retries": retries,
            "error": f"LLM generation failed: {e}",
        }

    print(f"\n[Generator] Generated SQL:\n{sql}\n")

    return {
        "sql_query": sql,
        "retries": retries,
        "error": None,  # Clear error on new generation
    }


def _clean_sql(text: str) -> str:
    """Strip markdown fences and extra whitespace from generated SQL."""
    if "```sql" in text:
        text = text.split("```sql")[1].split("```")[0]
    elif "```" in text:
        parts = text.split("```")
        if len(parts) >= 3:
            text = parts[1]

    text = text.strip()

    # Remove any leading/trailing non-SQL text (look for SELECT/WITH)
    for keyword in ("SELECT", "WITH", "INSERT", "UPDATE", "DELETE"):
        idx = text.upper().find(keyword)
        if idx != -1:
            text = text[idx:]
            break

    return text
