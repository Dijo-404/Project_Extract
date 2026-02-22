"""
LangGraph state machine — orchestrates the multi-agent Text-to-SQL pipeline.

Flow:  planner → schema_validator → resolver → generator → validator
                                                    ↑              │
                                                    └──── retry ───┘  (up to MAX_RETRIES)
"""

from typing import Any, TypedDict

from langgraph.graph import StateGraph, END

from text2sql import config
from text2sql.nodes.planner import planner_node
from text2sql.nodes.schema_validator import schema_validator_node
from text2sql.nodes.resolver import resolver_node
from text2sql.nodes.generator import generator_node
from text2sql.nodes.validator import validator_node


# ── State Definition ────────────────────────────────────────────────────────

class AgentState(TypedDict, total=False):
    """Shared state that flows through every node."""
    question: str               # Original natural language question
    plan: str                   # JSON plan from the planner
    relevant_tables: list[str]  # Tables selected by the planner (enriched by resolver)
    column_type_hints: dict     # Column type info from schema validator
    resolved_values: dict       # term → matched DB values
    sql_query: str              # Generated SQL
    error: str | None           # SQL execution error (triggers retry)
    retries: int                # Current retry count
    results: list[dict] | None  # Query results
    columns: list[str]          # Result column names
    row_count: int              # Number of result rows


# ── Conditional Edge Logic ──────────────────────────────────────────────────

def should_retry(state: dict) -> str:
    """Decide: retry SQL generation or finish."""
    if state.get("error") and state.get("retries", 0) < config.MAX_RETRIES:
        return "generator"
    return END


# ── Build the Graph ─────────────────────────────────────────────────────────

def build_graph() -> Any:
    """Construct and compile the LangGraph state machine."""
    workflow = StateGraph(AgentState)

    # Add nodes
    workflow.add_node("planner", planner_node)
    workflow.add_node("schema_validator", schema_validator_node)
    workflow.add_node("resolver", resolver_node)
    workflow.add_node("generator", generator_node)
    workflow.add_node("validator", validator_node)

    # Linear flow: planner → schema_validator → resolver → generator → validator
    workflow.set_entry_point("planner")
    workflow.add_edge("planner", "schema_validator")
    workflow.add_edge("schema_validator", "resolver")
    workflow.add_edge("resolver", "generator")
    workflow.add_edge("generator", "validator")

    # Conditional: validator → retry generator OR → END
    workflow.add_conditional_edges("validator", should_retry)

    return workflow.compile()


def run_query(question: str) -> dict:
    """
    Run a natural language question through the full pipeline.
    Returns the final state dict.
    """
    graph = build_graph()
    initial_state = {
        "question": question,
        "retries": 0,
        "error": None,
        "results": None,
    }
    final_state = graph.invoke(initial_state)
    return final_state
