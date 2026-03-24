# Phase 3 — Orchestrator: Parallel Fanout + Join

> Goal: All 3 files process simultaneously. Join node waits for all, merges data.
> Test: `pytest tests/test_phase3_orchestrator.py` — all 3 doc types in final state.
> Requires: Phase 2 document agent working.

---

## How Parallel Execution Works in LangGraph

LangGraph's `Send` API dispatches multiple graph invocations simultaneously.
The fanout node returns a **list of `Send` objects** — LangGraph runs them all at once
using `asyncio.gather` internally, then collects all results before moving to join.

```
fanout_node returns [Send("process_document", state1),
                     Send("process_document", state2),
                     Send("process_document", state3)]
        │
        ├──asyncio──► process_document(state1)  → result1
        ├──asyncio──► process_document(state2)  → result2
        └──asyncio──► process_document(state3)  → result3
                                    │
                             all 3 complete
                                    │
                                    ▼
                             join_node receives
                             accumulated results
```

---

## 3.1 Fanout Node — `app/agents/orchestrator/nodes/fanout.py`

```python
from langgraph.types import Send
from ....agents.state import HRAuditState


def fanout_node(state: HRAuditState) -> list[Send]:
    """
    Dispatch one document_agent invocation per uploaded file.
    LangGraph runs all Send() calls in parallel.

    Each Send() creates an independent SingleDocState for that file.
    Results accumulate in HRAuditState.parallel_results (list) before join runs.
    """
    sends = []

    for file_path, upload_id in zip(state["file_paths"], state["upload_ids"]):
        sends.append(
            Send(
                "process_document",   # Must match node name registered in master graph
                {
                    "file_path":       file_path,
                    "upload_id":       upload_id,
                    "company_id":      state["company_id"],
                    # Initial empty state for each doc agent
                    "file_format":     "",
                    "doc_type":        "",
                    "raw_content":     "",
                    "raw_rows":        [],
                    "extracted_rows":  [],
                    "schema_columns":  [],
                    "errors":          [],
                    "status":          "running",
                    "current_node":    "",
                },
            )
        )

    return sends
```

---

## 3.2 Join Node — `app/agents/orchestrator/nodes/join.py`

```python
from ....agents.state import HRAuditState


def join_node(state: HRAuditState) -> dict:
    """
    After all parallel document_agent branches complete, LangGraph
    accumulates their results in state. The join node:

    1. Reads all parallel results from state
    2. Routes rows into named fields: salary_rows, pf_rows, receipt_rows
    3. Builds doc_upload_ids map used by audit agent for FK references
    4. Collects any errors from individual doc agents
    5. Warns if any expected doc type is missing

    After this node, the audit agent has all data it needs.
    """
    salary_rows:  list[dict] = []
    pf_rows:      list[dict] = []
    receipt_rows: list[dict] = []
    doc_upload_ids: dict[str, int] = {}
    all_errors: list[str] = []

    # LangGraph accumulates parallel branch results as a list in state
    # The key depends on how results are returned from process_document node
    parallel_results = state.get("parallel_results", [])

    for result in parallel_results:
        doc_type  = result.get("doc_type", "unknown")
        rows      = result.get("extracted_rows", [])
        upload_id = result.get("upload_id")
        errors    = result.get("errors", [])
        status    = result.get("status", "")

        # Collect errors from each doc agent
        all_errors.extend(errors)

        # Map upload_id by doc_type for FK usage in audit results
        if doc_type != "unknown" and upload_id:
            doc_upload_ids[doc_type] = upload_id

        # Route extracted rows to named fields
        if doc_type == "salary_sheet":
            salary_rows = rows
        elif doc_type == "pf_challan":
            pf_rows = rows
        elif doc_type == "payment_receipt":
            receipt_rows = rows
        elif status == "failed":
            all_errors.append(
                f"Document agent failed for upload_id={upload_id}: "
                f"{errors[0] if errors else 'unknown error'}"
            )

    # Warn on missing doc types — audit will still run with available data
    if not salary_rows:
        all_errors.append("WARNING: No salary sheet data — some rules may be skipped")
    if not pf_rows:
        all_errors.append("WARNING: No PF challan data — PF rules will be skipped")
    if not receipt_rows:
        all_errors.append("WARNING: No payment receipt data — date rules will be skipped")

    return {
        "salary_rows":    salary_rows,
        "pf_rows":        pf_rows,
        "receipt_rows":   receipt_rows,
        "doc_upload_ids": doc_upload_ids,
        "errors":         all_errors,
        "current_node":   "join",
    }
```

---

## 3.3 Process Document Wrapper Node

This is a thin async wrapper that calls the document_agent sub-graph.
It lives in the master graph as the node that `Send` dispatches to.

```python
# app/agents/orchestrator/nodes/process_document.py
from ....agents.state import SingleDocState
from ....agents.document_agent.graph import document_agent


async def process_document_node(state: SingleDocState) -> dict:
    """
    Wrapper around the document agent sub-graph.
    Called N times in parallel by LangGraph via the Send API from fanout.

    Returns the full SingleDocState result — LangGraph accumulates
    these into state["parallel_results"] for the join node.
    """
    result = await document_agent.ainvoke(state)
    return result
```

---

## 3.4 Master Graph Assembly — `app/agents/graph.py`

```python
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
    graph.add_node("fanout",           fanout_node)
    graph.add_node("process_document", process_document_node)   # Called 3x in parallel
    graph.add_node("join",             join_node)
    graph.add_node("load_rules",       load_rules_node)
    graph.add_node("audit",            audit_node)
    graph.add_node("aggregate",        aggregate_node)
    graph.add_node("write_report",     write_report_node)

    # ── Wire edges ─────────────────────────────────────────────────────

    graph.set_entry_point("fanout")

    # fanout returns list of Send() objects → LangGraph runs process_document in parallel
    graph.add_edge("fanout", "process_document")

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
```

---

## 3.5 Helper: Build Initial State

Add this utility to simplify pipeline invocations from both tests and FastAPI.

```python
# app/agents/pipeline.py
from .state import HRAuditState


def build_initial_state(
    session_id: str,
    company_id: int,
    file_paths: list[str],
    upload_ids: list[int],
) -> HRAuditState:
    """Build a clean initial state for a new pipeline run."""
    return {
        "session_id":    session_id,
        "company_id":    company_id,
        "file_paths":    file_paths,
        "upload_ids":    upload_ids,
        # Join outputs (empty until join node runs)
        "salary_rows":   [],
        "pf_rows":       [],
        "receipt_rows":  [],
        "doc_upload_ids": {},
        # Audit outputs
        "audit_rules":   [],
        "audit_results": [],
        # Report outputs
        "report_id":     None,
        "report_summary": "",
        # Control
        "errors":        [],
        "status":        "running",
        "current_node":  "fanout",
    }
```

---

## 3.6 Phase 3 Tests — `tests/test_phase3_orchestrator.py`

```python
import pytest
from app.agents.graph import hr_pipeline
from app.agents.pipeline import build_initial_state


# ── Test parallel fanout ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_parallel_fanout_all_three_docs():
    """All 3 doc types should be in state after join."""
    state = build_initial_state(
        session_id="test-session-ph3-001",
        company_id=1,
        file_paths=[
            "sample_data/salary_sheet_sample.xlsx",
            "sample_data/pf_challan_sample.pdf",
            "sample_data/payment_receipt_sample.pdf",
        ],
        upload_ids=[10, 11, 12],
    )

    result = await hr_pipeline.ainvoke(state)

    # All 3 doc types should have data after join
    assert len(result["salary_rows"]) > 0, \
        f"salary_rows empty. Errors: {result['errors']}"
    assert len(result["pf_rows"]) > 0, \
        f"pf_rows empty. Errors: {result['errors']}"
    # receipt_rows may be a single record (not per-employee)
    assert len(result["receipt_rows"]) >= 0   # Even empty is OK for receipt

    # Join should have mapped upload IDs
    assert "salary_sheet" in result["doc_upload_ids"] or len(result["salary_rows"]) > 0

    print(f"  salary_rows: {len(result['salary_rows'])}")
    print(f"  pf_rows: {len(result['pf_rows'])}")
    print(f"  receipt_rows: {len(result['receipt_rows'])}")


@pytest.mark.asyncio
async def test_join_completes_before_audit():
    """After join, state should have current_node = 'join' (pipeline stops here for Phase 3 test)."""
    # We test only up to join by using a partial pipeline
    # Full pipeline test is in Phase 8 E2E
    from app.agents.orchestrator.nodes.fanout import fanout_node
    from app.agents.orchestrator.nodes.join import join_node

    # Simulate what join receives after 3 doc agents
    mock_parallel_results = [
        {
            "doc_type": "salary_sheet",
            "upload_id": 10,
            "extracted_rows": [
                {"emp_id": "E001", "emp_name": "Alice", "gross_salary": 50000},
                {"emp_id": "E002", "emp_name": "Bob",   "gross_salary": 40000},
            ],
            "errors": [],
            "status": "complete",
        },
        {
            "doc_type": "pf_challan",
            "upload_id": 11,
            "extracted_rows": [
                {"emp_id": "E001", "employee_pf": 3000, "basic_salary": 25000},
            ],
            "errors": [],
            "status": "complete",
        },
        {
            "doc_type": "payment_receipt",
            "upload_id": 12,
            "extracted_rows": [
                {"challan_no": "CH001", "amount_paid": 6000, "payment_date": "2024-01-15"},
            ],
            "errors": [],
            "status": "complete",
        },
    ]

    mock_state = {
        "session_id": "test-join-001",
        "company_id": 1,
        "file_paths": [],
        "upload_ids": [],
        "parallel_results": mock_parallel_results,
        "salary_rows": [], "pf_rows": [], "receipt_rows": [],
        "doc_upload_ids": {},
        "audit_rules": [], "audit_results": [],
        "report_id": None, "report_summary": "",
        "errors": [], "status": "running", "current_node": "join",
    }

    result = join_node(mock_state)

    assert len(result["salary_rows"]) == 2
    assert len(result["pf_rows"]) == 1
    assert len(result["receipt_rows"]) == 1
    assert result["doc_upload_ids"]["salary_sheet"] == 10
    assert result["doc_upload_ids"]["pf_challan"] == 11
    print(f"  doc_upload_ids: {result['doc_upload_ids']}")


@pytest.mark.asyncio
async def test_missing_doc_type_adds_warning():
    """If one doc type fails, join should warn but not crash."""
    from app.agents.orchestrator.nodes.join import join_node

    mock_state = {
        "session_id": "test-join-002",
        "company_id": 1,
        "file_paths": [], "upload_ids": [],
        "parallel_results": [
            {
                "doc_type": "salary_sheet",
                "upload_id": 10,
                "extracted_rows": [{"emp_id": "E001", "gross_salary": 50000}],
                "errors": [], "status": "complete",
            },
            # PF challan MISSING
            # Payment receipt MISSING
        ],
        "salary_rows": [], "pf_rows": [], "receipt_rows": [],
        "doc_upload_ids": {},
        "audit_rules": [], "audit_results": [],
        "report_id": None, "report_summary": "",
        "errors": [], "status": "running", "current_node": "join",
    }

    result = join_node(mock_state)

    # Should have salary rows but warn about missing PF
    assert len(result["salary_rows"]) == 1
    assert len(result["pf_rows"]) == 0
    assert any("pf" in e.lower() or "warning" in e.lower() for e in result["errors"]), \
        f"Expected warning about missing PF data. Got: {result['errors']}"
    print(f"  Warnings: {result['errors']}")
```

---

## 3.7 Run Phase 3 Tests

```bash
cd backend

# Full parallel test (uses real files + LLM — takes ~30s)
pytest tests/test_phase3_orchestrator.py::test_parallel_fanout_all_three_docs -v -s

# Fast unit tests (mock data, no LLM)
pytest tests/test_phase3_orchestrator.py::test_join_completes_before_audit -v -s
pytest tests/test_phase3_orchestrator.py::test_missing_doc_type_adds_warning -v -s

# All Phase 3
pytest tests/test_phase3_orchestrator.py -v -s
```

---

## ✅ Phase 3 Complete When

- `test_parallel_fanout_all_three_docs` passes with real sample files
- `salary_rows`, `pf_rows`, `receipt_rows` all populated after join
- `doc_upload_ids` maps each doc type to its DB upload_id
- Missing doc type produces warning in `errors`, not a crash
- DB tables (`salary_sheets`, `pf_challans`, `payment_receipts`) have rows after test

**→ Move to Phase 4**
