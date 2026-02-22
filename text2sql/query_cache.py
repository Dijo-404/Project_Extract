"""
Query cache — stores successful question→SQL mappings for few-shot learning.
On future queries, the most relevant cached examples are injected into
the generator prompt to improve SQL quality.
"""

import json
import os
from datetime import datetime, timezone

from text2sql import config


def _cache_path() -> str:
    return config.QUERY_CACHE_PATH


def load_cache() -> list[dict]:
    """Load the query cache from disk."""
    path = _cache_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return []


def save_successful_query(question: str, sql: str, row_count: int) -> None:
    """
    Cache a successful query for future few-shot examples.
    Only caches queries that returned results (row_count > 0).
    """
    if row_count <= 0:
        return

    cache = load_cache()

    # Deduplicate: don't cache the same question twice
    existing_questions = {entry["question"].lower().strip() for entry in cache}
    if question.lower().strip() in existing_questions:
        return

    entry = {
        "question": question,
        "sql": sql,
        "row_count": row_count,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    cache.append(entry)

    # Keep only the most recent 50 cached queries
    if len(cache) > 50:
        cache = cache[-50:]

    os.makedirs(os.path.dirname(_cache_path()), exist_ok=True)
    with open(_cache_path(), "w") as f:
        json.dump(cache, f, indent=2)


def get_few_shot_examples(question: str, max_examples: int = 3) -> str:
    """
    Return cached successful queries formatted as few-shot examples.
    For now, returns the most recent examples. A future version could
    use semantic similarity to pick the most relevant ones.
    """
    cache = load_cache()
    if not cache:
        return ""

    # Use the most recent examples (simple but effective)
    recent = cache[-max_examples:]

    lines = ["Previously successful queries for reference:"]
    for entry in recent:
        lines.append(f"\nQuestion: \"{entry['question']}\"")
        lines.append(f"SQL:\n{entry['sql']}")
        lines.append(f"(Returned {entry['row_count']} rows)")

    return "\n".join(lines)
