"""
Manual rule evaluator — no LLM.

Supports 3 rule types:
  - attendance_match : compare total/actual/incentive days between salary sheet and attendance register
  - ot_match         : compare OT hours and OT amount between salary sheet and OT register
  - epfo_12_percent  : verify EPFO deduction == 12% of EPFO wages in salary sheet
"""
from collections import defaultdict
from ....agents.state import HRAuditState
from ....db.database import SessionLocal
from ....db.models import AuditResult


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _get(row: dict, *keys: str):
    for key in keys:
        val = row.get(key)
        if val is not None and val != "" and val != "null":
            return val
    return None


def _to_float(val) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _within_tolerance(a: float, b: float, tolerance_pct: float) -> bool:
    if a == 0 and b == 0:
        return True
    base = max(abs(a), abs(b), 1.0)
    return abs(a - b) / base * 100 <= tolerance_pct


def _emp_key(row: dict) -> str | None:
    val = _get(row, "code", "emp_id", "sr_no", "employee_code", "emp_code")
    return str(val).strip() if val is not None else None


# ---------------------------------------------------------------------------
# Rule: attendance_match
# ---------------------------------------------------------------------------

def _run_attendance_match(
    salary_rows: list[dict],
    attendance_rows: list[dict],
    rule: dict,
) -> list[dict]:
    rule_name = rule["rule_name"]
    results: list[dict] = []

    att_by_code: dict[str, dict] = {}
    for row in attendance_rows:
        key = _emp_key(row)
        if key:
            att_by_code[key] = row

    if not attendance_rows:
        for row in salary_rows:
            key = _emp_key(row)
            if not key:
                continue
            results.append({
                "emp_id": key,
                "emp_name": str(_get(row, "name", "emp_name") or ""),
                "rule_key": "attendance_match",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "Attendance register not available — cannot verify attendance days.",
            })
        return results

    for row in salary_rows:
        key = _emp_key(row)
        if not key:
            continue

        emp_name = str(_get(row, "name", "emp_name") or "")
        att_row = att_by_code.get(key)

        if att_row is None:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "attendance_match",
                "rule_name": rule_name,
                "status": "WARN",
                "message": f"Employee {key} not found in attendance register.",
            })
            continue

        mismatches: list[str] = []

        sal_total = _to_float(_get(row, "total", "total_days"))
        att_total = _to_float(_get(att_row, "total_days", "total"))
        if sal_total is not None and att_total is not None and abs(sal_total - att_total) > 0:
            mismatches.append(f"total_days: salary={sal_total} vs attendance={att_total}")

        sal_actual = _to_float(_get(row, "actual_day_s", "actual_days", "actual_paid_days"))
        att_actual = _to_float(_get(att_row, "actual_paid_days", "actual_days", "actual_day_s"))
        if sal_actual is not None and att_actual is not None and abs(sal_actual - att_actual) > 0:
            mismatches.append(f"actual_days: salary={sal_actual} vs attendance={att_actual}")

        sal_inc = _to_float(_get(row, "incentive", "incentive_days"))
        att_inc = _to_float(_get(att_row, "incentive_days", "incentive"))
        if sal_inc is not None and att_inc is not None and abs(sal_inc - att_inc) > 0:
            mismatches.append(f"incentive_days: salary={sal_inc} vs attendance={att_inc}")

        if mismatches:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "attendance_match",
                "rule_name": rule_name,
                "status": "FAIL",
                "message": "; ".join(mismatches),
            })
        else:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "attendance_match",
                "rule_name": rule_name,
                "status": "PASS",
                "message": "Attendance days match across salary sheet and attendance register.",
            })

    return results


# ---------------------------------------------------------------------------
# Rule: ot_match
# ---------------------------------------------------------------------------

def _run_ot_match(
    salary_rows: list[dict],
    ot_rows: list[dict],
    rule: dict,
) -> list[dict]:
    rule_name = rule["rule_name"]
    cfg = rule.get("rule_config", {})
    tolerance_pct: float = float(cfg.get("tolerance_pct", 1.0))
    results: list[dict] = []

    ot_by_code: dict[str, dict] = {}
    for row in ot_rows:
        key = _emp_key(row)
        if key:
            ot_by_code[key] = row

    if not ot_rows:
        for row in salary_rows:
            key = _emp_key(row)
            if not key:
                continue
            sal_ot_h = _to_float(_get(row, "total_ot_hours", "ot_hours"))
            sal_ot_a = _to_float(_get(row, "ot_earn", "ot_amount"))
            if (sal_ot_h is None or sal_ot_h == 0) and (sal_ot_a is None or sal_ot_a == 0):
                continue
            results.append({
                "emp_id": key,
                "emp_name": str(_get(row, "name", "emp_name") or ""),
                "rule_key": "ot_match",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "OT register not available — cannot verify OT hours and amount.",
            })
        return results

    for row in salary_rows:
        key = _emp_key(row)
        if not key:
            continue

        emp_name = str(_get(row, "name", "emp_name") or "")
        sal_ot_h = _to_float(_get(row, "total_ot_hours", "ot_hours"))
        sal_ot_a = _to_float(_get(row, "ot_earn", "ot_amount"))
        ot_row = ot_by_code.get(key)

        if (sal_ot_h is None or sal_ot_h == 0) and (sal_ot_a is None or sal_ot_a == 0):
            if ot_row is None:
                continue
            ot_h = _to_float(_get(ot_row, "total_ot_hours", "ot_hours"))
            ot_a = _to_float(_get(ot_row, "ot_amount", "ot_earn"))
            if (ot_h is None or ot_h == 0) and (ot_a is None or ot_a == 0):
                continue

        if ot_row is None:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "ot_match",
                "rule_name": rule_name,
                "status": "WARN",
                "message": f"Employee {key} not found in OT register.",
            })
            continue

        ot_h = _to_float(_get(ot_row, "total_ot_hours", "ot_hours"))
        ot_a = _to_float(_get(ot_row, "ot_amount", "ot_earn"))
        mismatches: list[str] = []

        if sal_ot_h is not None and ot_h is not None:
            if not _within_tolerance(sal_ot_h, ot_h, tolerance_pct):
                mismatches.append(f"ot_hours: salary={sal_ot_h} vs OT register={ot_h}")

        if sal_ot_a is not None and ot_a is not None:
            if not _within_tolerance(sal_ot_a, ot_a, tolerance_pct):
                mismatches.append(f"ot_amount: salary={sal_ot_a} vs OT register={ot_a}")

        if mismatches:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "ot_match",
                "rule_name": rule_name,
                "status": "FAIL",
                "message": "; ".join(mismatches),
            })
        else:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "ot_match",
                "rule_name": rule_name,
                "status": "PASS",
                "message": "OT hours and amount match across salary sheet and OT register.",
            })

    return results


# ---------------------------------------------------------------------------
# Rule: epfo_12_percent
# ---------------------------------------------------------------------------

def _run_epfo_12_percent(
    salary_rows: list[dict],
    rule: dict,
) -> list[dict]:
    rule_name = rule["rule_name"]
    cfg = rule.get("rule_config", {})
    tolerance_pct: float = float(cfg.get("tolerance_pct", 0.5))
    results: list[dict] = []

    for row in salary_rows:
        key = _emp_key(row)
        if not key:
            continue

        emp_name = str(_get(row, "name", "emp_name") or "")
        epfo_wages = _to_float(_get(row, "epfo_wages", "wages_epf", "pf_basic", "basic_salary"))
        epfo_amount = _to_float(_get(row, "epfo", "pf", "employee_pf", "epf_ee_share"))

        if epfo_wages is None and epfo_amount is None:
            results.append({
                "emp_id": key, "emp_name": emp_name,
                "rule_key": "epfo_12_percent", "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO wages and EPFO amount fields not found in salary sheet row.",
            })
            continue

        if epfo_wages is None:
            results.append({
                "emp_id": key, "emp_name": emp_name,
                "rule_key": "epfo_12_percent", "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO wages field missing — cannot verify 12% rule.",
            })
            continue

        if epfo_amount is None:
            results.append({
                "emp_id": key, "emp_name": emp_name,
                "rule_key": "epfo_12_percent", "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO deduction field missing — cannot verify 12% rule.",
            })
            continue

        expected = round(epfo_wages * 0.12, 2)

        if _within_tolerance(epfo_amount, expected, tolerance_pct):
            actual_pct = (epfo_amount / epfo_wages * 100) if epfo_wages else 0
            results.append({
                "emp_id": key, "emp_name": emp_name,
                "rule_key": "epfo_12_percent", "rule_name": rule_name,
                "status": "PASS",
                "message": (
                    f"EPFO={epfo_amount} is {actual_pct:.2f}% of wages={epfo_wages} "
                    f"(expected={expected})."
                ),
            })
        else:
            actual_pct = (epfo_amount / epfo_wages * 100) if epfo_wages else 0
            results.append({
                "emp_id": key, "emp_name": emp_name,
                "rule_key": "epfo_12_percent", "rule_name": rule_name,
                "status": "FAIL",
                "message": (
                    f"EPFO={epfo_amount} ({actual_pct:.2f}%) does not match 12% of "
                    f"epfo_wages={epfo_wages} (expected={expected})."
                ),
            })

    return results


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

RULE_HANDLERS = {
    "attendance_match": _run_attendance_match,
    "ot_match": _run_ot_match,
    "epfo_12_percent": _run_epfo_12_percent,
}


def _evaluate_rules(
    salary_rows: list[dict],
    attendance_rows: list[dict],
    ot_rows: list[dict],
    rules: list[dict],
) -> list[dict]:
    all_results: list[dict] = []

    for rule in rules:
        rule_type = (rule.get("rule_config") or {}).get("type", rule.get("rule_key", ""))
        handler = RULE_HANDLERS.get(rule_type)
        if handler is None:
            continue

        if rule_type == "attendance_match":
            all_results += handler(salary_rows, attendance_rows, rule)
        elif rule_type == "ot_match":
            all_results += handler(salary_rows, ot_rows, rule)
        elif rule_type == "epfo_12_percent":
            all_results += handler(salary_rows, rule)

    return all_results


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------

def _save_audit_results(
    session_id: str,
    doc_upload_ids: dict,
    results: list[dict],
) -> None:
    db = SessionLocal()
    try:
        upload_id = (
            doc_upload_ids.get("salary_sheet")
            or doc_upload_ids.get("attendance_sheet")
            or next(iter(doc_upload_ids.values()), None)
        )
        records = [
            AuditResult(
                session_id=session_id,
                upload_id=upload_id,
                emp_id=r.get("emp_id", ""),
                emp_name=r.get("emp_name", ""),
                rule_key=r.get("rule_key", ""),
                rule_name=r.get("rule_name", ""),
                status=r.get("status", "WARN"),
                message=r.get("message", ""),
                details={},
            )
            for r in results
        ]
        db.bulk_save_objects(records)
        db.commit()
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def audit_node(state: HRAuditState) -> dict:
    salary_rows = state.get("salary_rows", [])
    attendance_rows = state.get("attendance_rows", [])
    ot_rows = state.get("ot_rows", [])
    rules = state.get("audit_rules", [])

    if not salary_rows:
        return {
            "audit_results": [],
            "errors": ["No salary sheet rows found — cannot run audit"],
            "current_node": "audit",
        }

    errors: list[str] = []
    all_results: list[dict] = []

    try:
        all_results = _evaluate_rules(salary_rows, attendance_rows, ot_rows, rules)
    except Exception as e:
        errors.append(f"Audit evaluation failed: {str(e)}")

    try:
        _save_audit_results(state["session_id"], state.get("doc_upload_ids", {}), all_results)
    except Exception as e:
        errors.append(f"DB save failed: {str(e)}")

    return {
        "audit_results": all_results,
        "errors": errors,
        "current_node": "audit",
    }
