from langgraph.graph import StateGraph, END
from ...agents.state import SingleDocState
from .nodes.classifier import classify_node
from .nodes.parser import parse_docling_node, parse_pandas_node
from .nodes.extractor import extract_node


# ── Routing functions ──────────────────────────────────────────────────────

def route_after_classify(state: SingleDocState) -> str:
    """Branch to the right parser based on file format detected by classifier."""
    if state.get("status") == "failed":
        return END      # Classifier failed — stop here, error is in state

    fmt = state.get("file_format", "unknown")

    if fmt in ("xlsx", "xls", "csv"):
        return "parse_pandas"
    elif fmt in ("pdf", "docx", "image"):
        return "parse_docling"
    else:
        return END      # Unknown format after classify — shouldn't happen but safe


def route_after_parse(state: SingleDocState) -> str:
    """Only proceed to extract if parsing produced some content."""
    has_content = bool(state.get("raw_content") or state.get("raw_rows"))
    if has_content:
        return "extract"
    return END


# ── Graph assembly ─────────────────────────────────────────────────────────

def build_document_agent() -> StateGraph:
    graph = StateGraph(SingleDocState)

    # Register all nodes
    graph.add_node("classify",       classify_node)
    graph.add_node("parse_pandas",   parse_pandas_node)
    graph.add_node("parse_docling",  parse_docling_node)
    graph.add_node("extract",        extract_node)

    # Entry point
    graph.set_entry_point("classify")

    # classify → branch to parser
    graph.add_conditional_edges(
        "classify",
        route_after_classify,
        {
            "parse_pandas":  "parse_pandas",
            "parse_docling": "parse_docling",
            END: END,
        },
    )

    # Both parsers → extract (or end on failure)
    graph.add_conditional_edges(
        "parse_pandas",
        route_after_parse,
        {"extract": "extract", END: END},
    )
    graph.add_conditional_edges(
        "parse_docling",
        route_after_parse,
        {"extract": "extract", END: END},
    )

    # extract always ends
    graph.add_edge("extract", END)

    return graph.compile()


# Singleton — compile once at module import, reuse for all invocations
document_agent = build_document_agent()
