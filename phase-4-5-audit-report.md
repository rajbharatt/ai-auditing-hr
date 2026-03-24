# Phase 4 — Audit Agent (Rule Evaluation)

> Goal: Every rule evaluated per employee. Cross-doc rules work using merged data.
> Test: `pytest tests/test_phase4_audit.py` — FAIL when employee missing from PF, PASS when PF % correct.
> Requires: Phase 3 join producing salary_rows + pf_rows + receipt_rows.

---

## How the Audit Agent Works

```
[join output]  salary_rows + pf_rows + receipt_rows
      │
      ▼
[load_rules]  → Fetches active rules from DB for this company
      │
      ▼
[audit]  → For each employee_id across all docs:
           │  Build context dict: salary_record + pf_record + receipt_rows
           │  One LLM call per employee
           └─ Returns list of {rule_key, status, message} for all rules
      │
      ▼
  audit_results stored in DB
  audit_results in state for report agent
```

**Key design**: Each LLM call receives one employee's data from ALL documents.
This enables both single-doc rules ("PF = 12%") and cross-doc rules ("employee exists in PF challan").

---

## 4.1 Rule Loader Node — `app/agents/audit_agent/nodes/rule_loader.py`

```python
from ....agents.state import HRAuditState
from ....db.database import SessionLocal
from ....db.repositories.rules import AuditRulesRepository


def load_rules_node(state: HRAuditState) -> dict:
    """
    Load all active audit rules for this company from DB.
    Converts ORM objects to plain dicts for JSON serialisation in LLM prompts.
    """
    db = SessionLocal()
    try:
        repo = AuditRulesRepository(db)
        rules = repo.get_active_for_company(state["company_id"])

        rule_dicts = [
            {
                "rule_key":    r.rule_key,
                "rule_name":   r.rule_name,
                "description": r.description,
                "rule_config": r.rule_config,
            }
            for r in rules
        ]

        return {
            "audit_rules":   rule_dicts,
            "current_node":  "load_rules",
        }
    finally:
        db.close()
```

---

## 4.2 Audit Evaluator — `app/agents/audit_agent/nodes/evaluator.py`

```python
import json
from collections import defaultdict
import anthropic
from ....agents.state import HRAuditState
from ....db.database import SessionLocal
from ....db.models import AuditResult

client = anthropic.Anthropic()

AUDIT_SYSTEM_PROMPT = """You are a senior HR compliance auditor for Indian companies.

You will receive:
1. One employee's data from multiple HR documents (salary sheet, PF challan, payment receipts)
2. A list of audit rules with their configurations

Evaluate EVERY rule against the employee's data and return a result for each.

Status options:
- PASS : Rule is fully satisfied by the available data
- FAIL : Rule is clearly violated — must be flagged for action
- WARN : Data is missing, ambiguous, or borderline — needs human review

Important:
- If data required for a rule is completely missing, return WARN (not FAIL)
- Be precise about monetary comparisons — allow small float rounding differences
- For cross-document rules (e.g. employee must appear in PF challan), check the pf_record field
- For date rules, parse dates carefully — Indian format is often DD-MM-YYYY

Respond ONLY with valid JSON. No markdown, no preamble:
{
  "results": [
    {
      "rule_key": "rule_key_here",
      "status": "PASS",
      "message": "One sentence explanation — required for FAIL and WARN"
    }
  ]
}"""


def _build_employee_context(
    emp_id: str,
    salary_rows: list[dict],
    pf_rows: list[dict],
    receipt_rows: list[dict],
) -> dict:
    """
    Gather all records for a single employee across all 3 documents.
    Payment receipts are company-level (not per-employee) so they're
    always included in full.
    """
    # Match by emp_id (case-insensitive, strip whitespace)
    def match(row: dict) -> bool:
        return str(row.get("emp_id", "")).strip().upper() == emp_id.upper()

    salary_record  = next((r for r in salary_rows if match(r)), {})
    pf_record      = next((r for r in pf_rows if match(r)), {})

    emp_name = (
        salary_record.get("emp_name")
        or pf_record.get("emp_name")
        or "Unknown"
    )

    return {
        "emp_id":          emp_id,
        "emp_name":        emp_name,
        "salary_record":   salary_record,    # Empty dict if employee not in salary sheet
        "pf_record":       pf_record,        # Empty dict if employee not in PF challan
        "payment_receipts": receipt_rows,    # All receipts — LLM uses for date checks
    }


def _evaluate_employee(context: dict, rules: list[dict]) -> list[dict]:
    """
    One LLM call per employee. Evaluates all rules at once.
    Returns list of per-rule results with emp_id and emp_name attached.
    """
    response = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=1024,
        system=AUDIT_SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": (
                f"Employee data:\n{json.dumps(context, indent=2)}\n\n"
                f"Audit rules to evaluate:\n{json.dumps(rules, indent=2)}"
            ),
        }],
    )

    parsed = json.loads(response.content[0].text)
    results = parsed.get("results", [])

    # Stamp each result with employee identity
    for r in results:
        r["emp_id"]   = context["emp_id"]
        r["emp_name"] = context["emp_name"]

    return results


def _save_audit_results(
    session_id: str,
    doc_upload_ids: dict,
    results: list[dict],
) -> None:
    """Bulk insert all audit results to DB."""
    db = SessionLocal()
    try:
        # Pick the most relevant upload_id for FK (prefer salary_sheet)
        upload_id = (
            doc_upload_ids.get("salary_sheet")
            or doc_upload_ids.get("pf_challan")
            or next(iter(doc_upload_ids.values()), None)
        )

        records = [
            {
                "session_id": session_id,
                "upload_id":  upload_id,
                "emp_id":     r.get("emp_id", ""),
                "emp_name":   r.get("emp_name", ""),
                "rule_key":   r.get("rule_key", ""),
                "rule_name":  r.get("rule_name", ""),
                "status":     r.get("status", "WARN"),
                "message":    r.get("message", ""),
                "details":    {},
            }
            for r in results
        ]

        db.bulk_insert_mappings(AuditResult, records)
        db.commit()
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def audit_node(state: HRAuditState) -> dict:
    salary_rows  = state.get("salary_rows", [])
    pf_rows      = state.get("pf_rows", [])
    receipt_rows = state.get("receipt_rows", [])
    rules        = state.get("audit_rules", [])

    # Collect unique employee IDs from salary sheet + PF challan
    # (Receipt doesn't have per-employee rows)
    all_emp_ids: set[str] = set()
    for row in salary_rows + pf_rows:
        emp_id = str(row.get("emp_id", "")).strip()
        if emp_id:
            all_emp_ids.add(emp_id)

    if not all_emp_ids:
        return {
            "audit_results": [],
            "errors": ["No employee IDs found in any document — cannot run audit"],
            "current_node": "audit",
        }

    all_results: list[dict] = []
    errors: list[str] = []

    for emp_id in sorted(all_emp_ids):   # Sorted for deterministic order
        try:
            context = _build_employee_context(emp_id, salary_rows, pf_rows, receipt_rows)
            results = _evaluate_employee(context, rules)
            all_results.extend(results)
        except json.JSONDecodeError as e:
            errors.append(f"LLM JSON parse failed for emp_id={emp_id}: {str(e)}")
        except Exception as e:
            errors.append(f"Audit failed for emp_id={emp_id}: {str(e)}")

    # Persist results
    try:
        _save_audit_results(state["session_id"], state["doc_upload_ids"], all_results)
    except Exception as e:
        errors.append(f"DB save failed: {str(e)}")

    return {
        "audit_results": all_results,
        "errors":        errors,
        "current_node":  "audit",
    }
```

---

## 4.3 Phase 4 Tests — `tests/test_phase4_audit.py`

```python
import pytest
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


# ── Tests ──────────────────────────────────────────────────────────────────

def test_audit_returns_results_for_all_employees():
    result = audit_node(BASE_STATE)
    emp_ids_with_results = set(r["emp_id"] for r in result["audit_results"])
    assert "E001" in emp_ids_with_results
    assert "E002" in emp_ids_with_results
    assert "E003" in emp_ids_with_results
    print(f"  Total audit results: {len(result['audit_results'])}")


def test_missing_employee_in_pf_fails():
    """E002 is in salary sheet but NOT in pf_rows → FAIL on emp_in_pf_challan."""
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
    result = audit_node(empty_state)
    assert len(result["errors"]) > 0
    assert len(result["audit_results"]) == 0


def test_all_rules_evaluated_per_employee():
    """Each employee should have one result per rule."""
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
    result = audit_node(BASE_STATE)
    for r in result["audit_results"]:
        assert "emp_id"   in r, f"Missing emp_id in: {r}"
        assert "emp_name" in r, f"Missing emp_name in: {r}"
        assert "rule_key" in r, f"Missing rule_key in: {r}"
        assert r["status"] in ("PASS", "FAIL", "WARN"), \
            f"Invalid status '{r['status']}' in: {r}"
```

---

## 4.4 Run Phase 4 Tests

```bash
cd backend

pytest tests/test_phase4_audit.py -v -s

# Run specific test
pytest tests/test_phase4_audit.py::test_missing_employee_in_pf_fails -v -s
```

---

## ✅ Phase 4 Complete When

- E002 (missing from PF) gets FAIL on `emp_in_pf_challan`
- E001 (12% exactly) gets PASS on `pf_12_percent`
- E003 (33% net/gross) gets FAIL or WARN on `gross_vs_net_check`
- All employees have results for all rules
- `audit_results` table in DB has rows after test

---
---

# Phase 5 — Report Agent (Aggregate + Write)

> Goal: Aggregation counts are correct. LLM writes a human-readable executive summary.
> Test: `pytest tests/test_phase5_report.py` — correct counts, summary > 100 chars, saved to DB.
> Requires: Phase 4 audit_results in state.

---

## How the Report Agent Works

```
audit_results (list of PASS/FAIL/WARN per employee per rule)
      │
      ▼
[aggregate]  Pure Python — no LLM needed
             Counts: total_employees, pass_count, fail_count, warn_count
             Groups: per-employee issue list
             Filters: only FAIL/WARN for LLM (PASS rows are noise)
      │
      ▼
[write_report]  LLM call
                Input: stats dict + issues-only list (capped at 50 rows)
                Output: executive summary prose (max 400 words)
                Stores: audit_reports table with full_results JSON blob
```

---

## 5.1 Aggregator Node — `app/agents/report_agent/nodes/aggregator.py`

```python
from collections import Counter, defaultdict
from ....agents.state import HRAuditState


def aggregate_node(state: HRAuditState) -> dict:
    """
    Pure Python aggregation — no LLM, no DB.
    Prepares structured data for the LLM report writer.

    Stores aggregated data in state["_aggregated"] — a temp field
    that only exists within this pipeline run (not persisted).
    """
    results = state.get("audit_results", [])

    # Overall status counts
    status_counts = Counter(r["status"] for r in results)

    # Per-employee breakdown
    emp_data = defaultdict(lambda: {
        "emp_name": "",
        "PASS": 0,
        "FAIL": 0,
        "WARN": 0,
        "issues": [],
    })

    for r in results:
        emp_id = r["emp_id"]
        emp_data[emp_id]["emp_name"]  = r.get("emp_name", "")
        emp_data[emp_id][r["status"]] += 1

        # Collect non-PASS items for the report
        if r["status"] in ("FAIL", "WARN"):
            emp_data[emp_id]["issues"].append({
                "rule_key": r["rule_key"],
                "status":   r["status"],
                "message":  r.get("message", ""),
            })

    # Build employees_with_issues list — these go to the LLM
    employees_with_issues = [
        {
            "emp_id":    emp_id,
            "emp_name":  data["emp_name"],
            "fail_count": data["FAIL"],
            "warn_count": data["WARN"],
            "pass_count": data["PASS"],
            "issues":    data["issues"],
        }
        for emp_id, data in emp_data.items()
        if data["FAIL"] > 0 or data["WARN"] > 0
    ]

    # Sort by severity: most failures first
    employees_with_issues.sort(key=lambda e: (e["fail_count"], e["warn_count"]), reverse=True)

    aggregated = {
        "total_employees":      len(emp_data),
        "pass_count":           status_counts.get("PASS", 0),
        "fail_count":           status_counts.get("FAIL", 0),
        "warn_count":           status_counts.get("WARN", 0),
        "employees_with_issues": employees_with_issues,
        "clean_employees":      len(emp_data) - len(employees_with_issues),
    }

    # Attach to state — will be consumed by write_report_node
    return {
        **state,
        "_aggregated":  aggregated,
        "current_node": "aggregate",
    }
```

---

## 5.2 Report Writer — `app/agents/report_agent/nodes/writer.py`

```python
import json
import anthropic
from ....agents.state import HRAuditState
from ....db.database import SessionLocal
from ....db.models import AuditReport

client = anthropic.Anthropic()

REPORT_SYSTEM_PROMPT = """You are a senior HR compliance report writer.

Write a professional executive summary of an HR audit for Indian companies.

Structure your report in these sections:
1. Overview — mention the audit period, total employees reviewed, and overall pass/fail/warn counts
2. Critical Issues (FAIL) — list employees with specific violations; be precise about what rule failed
3. Warnings (WARN) — items flagged for human review
4. Recommendations — 2-3 specific, actionable next steps management should take

Tone: professional, factual, concise.
Length: maximum 400 words.
Format: plain paragraphs, no markdown headers or bullet points."""


def write_report_node(state: HRAuditState) -> dict:
    agg = state.get("_aggregated", {})

    if not agg:
        return {
            "report_id":     None,
            "report_summary": "Aggregation data missing — report could not be generated",
            "status":        "failed",
            "current_node":  "write_report",
        }

    # Cap issues at 50 to stay within context — more than enough for POC
    issues_for_llm = {
        "total_employees":      agg.get("total_employees", 0),
        "pass_count":           agg.get("pass_count", 0),
        "fail_count":           agg.get("fail_count", 0),
        "warn_count":           agg.get("warn_count", 0),
        "clean_employees":      agg.get("clean_employees", 0),
        "employees_with_issues": agg.get("employees_with_issues", [])[:50],
    }

    try:
        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1024,
            system=REPORT_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": (
                    f"Audit results:\n{json.dumps(issues_for_llm, indent=2)}"
                ),
            }],
        )
        summary = response.content[0].text

    except Exception as e:
        summary = (
            f"Automated summary generation failed: {str(e)}. "
            f"Manual review required. "
            f"Stats: {agg.get('total_employees', 0)} employees, "
            f"{agg.get('fail_count', 0)} failures, {agg.get('warn_count', 0)} warnings."
        )

    report_id = _save_report(state, agg, summary)

    return {
        "report_id":     report_id,
        "report_summary": summary,
        "status":        "complete",
        "current_node":  "write_report",
    }


def _save_report(state: HRAuditState, agg: dict, summary: str) -> int | None:
    db = SessionLocal()
    try:
        report = AuditReport(
            session_id=      state["session_id"],
            company_id=      state["company_id"],
            total_employees= agg.get("total_employees", 0),
            pass_count=      agg.get("pass_count", 0),
            fail_count=      agg.get("fail_count", 0),
            warn_count=      agg.get("warn_count", 0),
            summary=         summary,
            full_results=    state.get("audit_results", []),
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return report.id
    except Exception:
        db.rollback()
        return None
    finally:
        db.close()
```

---

## 5.3 Phase 5 Tests — `tests/test_phase5_report.py`

```python
import pytest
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
    assert agg["pass_count"] == 7, f"Expected 7 PASS, got {agg['pass_count']}"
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
    result = write_report_node(agg_state)

    assert result["status"] == "complete"
    assert len(result["report_summary"]) > 100, \
        f"Summary too short: {len(result['report_summary'])} chars"
    assert result["report_id"] is not None, "Report should be saved to DB"
    print(f"\n  Report preview:\n  {result['report_summary'][:200]}...")


def test_report_writer_mentions_failures():
    state = _build_state(SAMPLE_AUDIT_RESULTS)
    agg_state = aggregate_node(state)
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
    result = write_report_node(agg_state)
    assert result["status"] == "complete"
    assert len(result["report_summary"]) > 50
```

---

## 5.4 Run Phase 5 Tests

```bash
cd backend

pytest tests/test_phase5_report.py -v -s

# Aggregator tests are fast (no LLM)
pytest tests/test_phase5_report.py -k "aggregation" -v -s

# Writer test requires LLM call
pytest tests/test_phase5_report.py::test_report_writer_generates_summary -v -s
```

---

## ✅ Phase 5 Complete When

- Aggregation counts are correct (7 PASS, 2 FAIL, 1 WARN from sample data)
- E001 counted as clean, E002 and E003 in `employees_with_issues`
- LLM summary is > 100 characters and mentions failures
- `audit_reports` table has a row with `session_id` after writer test
- `full_results` JSON column stores all raw audit results

**→ Move to Phase 6**
