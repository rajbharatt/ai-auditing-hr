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
