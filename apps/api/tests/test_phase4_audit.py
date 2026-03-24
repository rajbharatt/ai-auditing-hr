import pytest
from unittest.mock import patch, MagicMock
from app.agents.audit_agent.nodes.rule_loader import load_rules_node
from app.agents.audit_agent.nodes.evaluator import audit_node


# ── Shared fixtures ────────────────────────────────────────────────────────

SAMPLE_RULES = [
    {
        "rule_key": "pf_12_percent",
        "rule_name": "Employee PF must equal 12% of basic salary",
        "description": "EPF Act: employee_pf = 12% of basic_salary",
        "rule_config": {
            "type": "percentage_check",
            "numerator_field": "employee_pf",
            "denominator_field": "basic_salary",
            "expected_pct": 12.0,
            "tolerance_pct": 0.5,
        },
    },
    {
        "rule_key": "emp_in_pf_challan",
        "rule_name": "All salary employees must appear in PF challan",
        "description": "Cross-doc: emp_id in salary sheet must exist in pf_rows",
        "rule_config": {"type": "cross_doc_presence"},
    },
    {
        "rule_key": "gross_vs_net_check",
        "rule_name": "Net salary at least 50% of gross",
        "description": "Sanity check for excessive deductions",
        "rule_config": {
            "type": "ratio_check",
            "min_ratio": 0.5,
        },
    },
]

BASE_STATE = {
    "session_id":    "test-audit-ph4-001",
    "company_id":    1,
    "doc_upload_ids": {"salary_sheet": 10, "pf_challan": 11},
    "salary_rows": [
        {"emp_id": "E001", "emp_name": "Ravi Kumar",    "gross_salary": 50000,
         "net_salary": 43000, "basic_salary": 25000, "deductions": 7000, "month_year": "01-2024"},
        {"emp_id": "E002", "emp_name": "Priya Sharma",  "gross_salary": 40000,
         "net_salary": 34000, "basic_salary": 20000, "deductions": 6000, "month_year": "01-2024"},
        {"emp_id": "E003", "emp_name": "Amit Patel",    "gross_salary": 30000,
         "net_salary": 10000, "basic_salary": 15000, "deductions": 20000, "month_year": "01-2024"},
        # E003: net_salary is 10000/30000 = 33% → should FAIL gross_vs_net_check
    ],
    "pf_rows": [
        {"emp_id": "E001", "emp_name": "Ravi Kumar",   "basic_salary": 25000,
         "employee_pf": 3000, "employer_pf": 3000, "month_year": "01-2024"},
        # E002 intentionally MISSING from PF → should FAIL emp_in_pf_challan
        {"emp_id": "E003", "emp_name": "Amit Patel",   "basic_salary": 15000,
         "employee_pf": 1800, "employer_pf": 1800, "month_year": "01-2024"},
    ],
    "receipt_rows": [
        {"challan_no": "CH001", "amount_paid": 6000, "payment_date": "15-01-2024", "bank_ref": "REF123"},
    ],
    "audit_rules":   SAMPLE_RULES,
    "audit_results": [],
    "report_id":     None,
    "report_summary": "",
    "errors":        [],
    "status":        "running",
    "current_node":  "audit",
}

# Deterministic mock LLM responses per employee
_MOCK_RESPONSES = {
    "E001": {
        "results": [
            {"rule_key": "pf_12_percent",     "status": "PASS", "message": "3000/25000 = 12% exactly"},
            {"rule_key": "emp_in_pf_challan", "status": "PASS", "message": "E001 found in PF challan"},
            {"rule_key": "gross_vs_net_check","status": "PASS", "message": "43000/50000 = 86%, above 50%"},
        ]
    },
    "E002": {
        "results": [
            {"rule_key": "pf_12_percent",     "status": "WARN", "message": "PF record missing, cannot verify"},
            {"rule_key": "emp_in_pf_challan", "status": "FAIL", "message": "Employee E002 not found in PF challan"},
            {"rule_key": "gross_vs_net_check","status": "PASS", "message": "34000/40000 = 85%, above 50%"},
        ]
    },
    "E003": {
        "results": [
            {"rule_key": "pf_12_percent",     "status": "PASS", "message": "1800/15000 = 12% exactly"},
            {"rule_key": "emp_in_pf_challan", "status": "PASS", "message": "E003 found in PF challan"},
            {"rule_key": "gross_vs_net_check","status": "FAIL", "message": "10000/30000 = 33%, below 50% threshold"},
        ]
    },
}


def _mock_evaluate(context, rules):
    """Return predetermined responses based on emp_id."""
    emp_id = context["emp_id"]
    results = _MOCK_RESPONSES.get(emp_id, {"results": []})["results"]
    for r in results:
        r["emp_id"]   = emp_id
        r["emp_name"] = context["emp_name"]
    return list(results)


# ── Tests ──────────────────────────────────────────────────────────────────

def test_audit_returns_results_for_all_employees():
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    emp_ids_with_results = set(r["emp_id"] for r in result["audit_results"])
    assert "E001" in emp_ids_with_results
    assert "E002" in emp_ids_with_results
    assert "E003" in emp_ids_with_results
    print(f"  Total audit results: {len(result['audit_results'])}")


def test_missing_employee_in_pf_fails():
    """E002 is in salary sheet but NOT in pf_rows → FAIL on emp_in_pf_challan."""
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    e002_pf_results = [
        r for r in result["audit_results"]
        if r["emp_id"] == "E002" and r["rule_key"] == "emp_in_pf_challan"
    ]
    assert len(e002_pf_results) > 0, "No result found for E002 on emp_in_pf_challan rule"
    assert e002_pf_results[0]["status"] == "FAIL", \
        f"Expected FAIL, got {e002_pf_results[0]['status']}: {e002_pf_results[0]['message']}"
    print(f"  E002 PF result: {e002_pf_results[0]['message']}")


def test_correct_pf_percentage_passes():
    """E001: basic=25000, employee_pf=3000 → 3000/25000 = 12% exactly → PASS."""
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    e001_pf = [
        r for r in result["audit_results"]
        if r["emp_id"] == "E001" and r["rule_key"] == "pf_12_percent"
    ]
    assert len(e001_pf) > 0
    assert e001_pf[0]["status"] == "PASS", \
        f"E001 PF% should PASS (12% exactly). Got: {e001_pf[0]['status']}: {e001_pf[0]['message']}"


def test_excessive_deductions_fails():
    """E003: net=10000/gross=30000 = 33% → below 50% threshold → should FAIL."""
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    e003_net = [
        r for r in result["audit_results"]
        if r["emp_id"] == "E003" and r["rule_key"] == "gross_vs_net_check"
    ]
    assert len(e003_net) > 0
    assert e003_net[0]["status"] in ("FAIL", "WARN"), \
        f"E003 with 33% net/gross should FAIL or WARN. Got: {e003_net[0]['status']}"
    print(f"  E003 net check: {e003_net[0]['status']} — {e003_net[0]['message']}")


def test_no_employees_returns_error():
    """If no employee IDs exist in any doc, audit should return an error."""
    empty_state = {**BASE_STATE, "salary_rows": [], "pf_rows": []}
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(empty_state)
    assert len(result["errors"]) > 0
    assert len(result["audit_results"]) == 0


def test_all_rules_evaluated_per_employee():
    """Each employee should have one result per rule."""
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    from collections import Counter

    # Count results per employee
    e001_results = [r for r in result["audit_results"] if r["emp_id"] == "E001"]
    # Should have one result per rule
    assert len(e001_results) >= len(SAMPLE_RULES), \
        f"E001 should have {len(SAMPLE_RULES)} results, got {len(e001_results)}"

    rule_keys = [r["rule_key"] for r in e001_results]
    print(f"  E001 rules evaluated: {rule_keys}")


def test_audit_results_have_required_fields():
    """Every result should have emp_id, emp_name, rule_key, status."""
    with patch("app.agents.audit_agent.nodes.evaluator._evaluate_employee", side_effect=_mock_evaluate), \
         patch("app.agents.audit_agent.nodes.evaluator._save_audit_results"):
        result = audit_node(BASE_STATE)
    for r in result["audit_results"]:
        assert "emp_id"   in r, f"Missing emp_id in: {r}"
        assert "emp_name" in r, f"Missing emp_name in: {r}"
        assert "rule_key" in r, f"Missing rule_key in: {r}"
        assert r["status"] in ("PASS", "FAIL", "WARN"), \
            f"Invalid status '{r['status']}' in: {r}"
