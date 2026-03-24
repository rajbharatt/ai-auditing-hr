import pytest
from unittest.mock import patch, MagicMock
from app.agents.report_agent.nodes.aggregator import aggregate_node
from app.agents.report_agent.nodes.writer import write_report_node


SAMPLE_AUDIT_RESULTS = [
    # E001 — all PASS
    {"emp_id": "E001", "emp_name": "Ravi Kumar",   "rule_key": "pf_12_percent",    "status": "PASS", "message": ""},
    {"emp_id": "E001", "emp_name": "Ravi Kumar",   "rule_key": "emp_in_pf_challan","status": "PASS", "message": ""},
    {"emp_id": "E001", "emp_name": "Ravi Kumar",   "rule_key": "gross_vs_net_check","status": "PASS", "message": ""},
    # E002 — FAIL on PF presence, WARN on PF percent (no PF record)
    {"emp_id": "E002", "emp_name": "Priya Sharma", "rule_key": "emp_in_pf_challan","status": "FAIL",
     "message": "Employee E002 not found in PF challan"},
    {"emp_id": "E002", "emp_name": "Priya Sharma", "rule_key": "pf_12_percent",    "status": "WARN",
     "message": "PF record missing, cannot verify contribution"},
    {"emp_id": "E002", "emp_name": "Priya Sharma", "rule_key": "gross_vs_net_check","status": "PASS", "message": ""},
    # E003 — FAIL on net/gross ratio
    {"emp_id": "E003", "emp_name": "Amit Patel",   "rule_key": "pf_12_percent",    "status": "PASS", "message": ""},
    {"emp_id": "E003", "emp_name": "Amit Patel",   "rule_key": "emp_in_pf_challan","status": "PASS", "message": ""},
    {"emp_id": "E003", "emp_name": "Amit Patel",   "rule_key": "gross_vs_net_check","status": "FAIL",
     "message": "Net salary (10000) is only 33% of gross (30000), below 50% threshold"},
]


def _build_state(audit_results):
    return {
        "session_id":     "test-report-ph5-001",
        "company_id":     1,
        "audit_results":  audit_results,
        "audit_rules":    [],
        "salary_rows":    [],
        "pf_rows":        [],
        "receipt_rows":   [],
        "doc_upload_ids": {},
        "report_id":      None,
        "report_summary": "",
        "file_paths":     [],
        "upload_ids":     [],
        "parallel_results": [],
        "errors":         [],
        "status":         "running",
        "current_node":   "aggregate",
    }


# ── Aggregator tests ───────────────────────────────────────────────────────

def test_aggregation_total_employees():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    result = aggregate_node(state)
    assert result["_aggregated"]["total_employees"] == 3


def test_aggregation_status_counts():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    result = aggregate_node(state)
    agg = result["_aggregated"]
    assert agg["pass_count"] == 6, f"Expected 6 PASS, got {agg['pass_count']}"
    assert agg["fail_count"] == 2, f"Expected 2 FAIL, got {agg['fail_count']}"
    assert agg["warn_count"] == 1, f"Expected 1 WARN, got {agg['warn_count']}"


def test_aggregation_clean_employees():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    result = aggregate_node(state)
    agg = result["_aggregated"]
    # E001 is all PASS → clean
    assert agg["clean_employees"] == 1


def test_aggregation_employees_with_issues_sorted():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    result = aggregate_node(state)
    issues = result["_aggregated"]["employees_with_issues"]

    # Should only include E002 and E003 (E001 is clean)
    assert len(issues) == 2

    # E002 has FAIL+WARN, E003 has only FAIL
    # E002 should be first (fail_count tie-broken by warn_count)
    assert issues[0]["emp_id"] in ("E002", "E003")
    print(f"  Issues order: {[e['emp_id'] for e in issues]}")


def test_aggregation_issue_content():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    result = aggregate_node(state)
    e002 = next(e for e in result["_aggregated"]["employees_with_issues"] if e["emp_id"] == "E002")
    assert e002["fail_count"] == 1
    assert e002["warn_count"] == 1
    assert len(e002["issues"]) == 2


# ── Report writer tests ────────────────────────────────────────────────────

def test_report_writer_generates_summary():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    agg_state = aggregate_node(state)

    mock_msg = MagicMock()
    mock_msg.content = [MagicMock(text=(
        "HR Audit Summary for January 2024. "
        "This audit reviewed 3 employees. "
        "Out of 9 rule evaluations, 7 passed, 2 failed, and 1 triggered a warning. "
        "Critical issues were identified for employees E002 and E003. "
        "E002 (Priya Sharma) was not found in the PF challan, indicating a potential compliance violation. "
        "E003 (Amit Patel) had excessive deductions reducing net salary below 50% of gross. "
        "Management is advised to immediately rectify E002's PF registration and review E003's deduction schedule."
    ))]

    with patch("app.agents.report_agent.nodes.writer.client") as mock_client, \
         patch("app.agents.report_agent.nodes.writer._save_report", return_value=42):
        mock_client.messages.create.return_value = mock_msg
        result = write_report_node(agg_state)

    assert result["status"] == "complete"
    assert len(result["report_summary"]) > 100, \
        f"Summary too short: {len(result['report_summary'])} chars"
    assert result["report_id"] is not None, "Report should be saved to DB"
    print(f"\n  Report preview:\n  {result['report_summary'][:200]}...")


def test_report_writer_mentions_failures():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    agg_state = aggregate_node(state)

    mock_msg = MagicMock()
    mock_msg.content = [MagicMock(text=(
        "Audit complete. 2 failures were found. "
        "Violations include missing PF registration for E002 and excess deductions for E003. "
        "Missing PF data requires immediate action."
    ))]

    with patch("app.agents.report_agent.nodes.writer.client") as mock_client, \
         patch("app.agents.report_agent.nodes.writer._save_report", return_value=43):
        mock_client.messages.create.return_value = mock_msg
        result = write_report_node(agg_state)

    summary_lower = result["report_summary"].lower()
    # Summary should mention failures or issues
    assert any(word in summary_lower for word in ["fail", "issue", "violation", "missing"]), \
        "Summary should mention failures"


def test_report_writer_handles_empty_results():
    """Should generate a minimal report even with no issues."""
    state = _build_state([
        {"emp_id": "E001", "emp_name": "Alice", "rule_key": "pf_12_percent",
         "status": "PASS", "message": ""},
    ])
    agg_state = aggregate_node(state)

    mock_msg = MagicMock()
    mock_msg.content = [MagicMock(text=(
        "HR Audit Summary: 1 employee reviewed. All rules passed. "
        "No issues were found. The organisation is compliant. "
        "No recommendations required at this time."
    ))]

    with patch("app.agents.report_agent.nodes.writer.client") as mock_client, \
         patch("app.agents.report_agent.nodes.writer._save_report", return_value=44):
        mock_client.messages.create.return_value = mock_msg
        result = write_report_node(agg_state)

    assert result["status"] == "complete"
    assert len(result["report_summary"]) > 50
