from langgraph.graph import StateGraph, END
from .state import HRAuditState, SingleDocState
from .orchestrator.nodes.fanout import fanout_node
from .orchestrator.nodes.join import join_node
from .orchestrator.nodes.process_document import process_document_node
from .audit_agent.nodes.rule_loader import load_rules_node
from .audit_agent.nodes.evaluator import audit_node
from .report_agent.nodes.aggregator import aggregate_node
from .report_agent.nodes.writer import write_report_node


def build_master_graph() -> StateGraph:
    graph = StateGraph(HRAuditState)

    # ── Register all nodes ─────────────────────────────────────────────
    graph.add_node("process_document", process_document_node)   # Called N times in parallel
    graph.add_node("join",             join_node)
    graph.add_node("load_rules",       load_rules_node)
    graph.add_node("audit",            audit_node)
    graph.add_node("aggregate",        aggregate_node)
    graph.add_node("write_report",     write_report_node)

    # ── Fanout: conditional entry point using Send API ─────────────────
    # fanout_node returns a list of Send objects, one per file.
    # LangGraph dispatches each Send to process_document in parallel, passing
    # the SingleDocState dict as the node input for that branch.
    graph.set_conditional_entry_point(
        fanout_node,
        path_map={"process_document": "process_document"},
    )

    # All parallel process_document branches converge to join
    graph.add_edge("process_document", "join")

    # Sequential pipeline after join
    graph.add_edge("join",         "load_rules")
    graph.add_edge("load_rules",   "audit")
    graph.add_edge("audit",        "aggregate")
    graph.add_edge("aggregate",    "write_report")
    graph.add_edge("write_report", END)

    return graph.compile()


# Module-level singleton — built once, reused for every pipeline invocation
hr_pipeline = build_master_graph()
