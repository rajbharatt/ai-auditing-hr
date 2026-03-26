from __future__ import annotations

from datetime import datetime
from collections import defaultdict

from fastapi import APIRouter, HTTPException
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage, SystemMessage

from ...config import settings
from ...db.database import SessionLocal
from ...db.models import (
    DocumentUpload,
    DocumentExtractedData,
    SalarySheet,
    AuditResult,
    AuditReport,
    AuditRule,
)

router = APIRouter(prefix="/api/audit", tags=["Audit"])

GEMINI_REPORT_SYSTEM = """You are a senior HR compliance report writer for Indian companies.

Write a professional executive summary of an HR payroll audit.

Structure:
1. Overview — audit period, total employees reviewed, overall pass/fail/warn counts
2. Critical Issues (FAIL) — specific violations per employee with details
3. Warnings (WARN) — items needing human review
4. Recommendations — 2-3 specific, actionable next steps

Tone: professional, factual, concise. Max 400 words. Plain paragraphs only, no markdown headers."""


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _get(row: dict, *keys: str):
    """Return the first non-None value from the given field name candidates."""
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
    """True if |a - b| is within tolerance_pct% of the larger value."""
    if a == 0 and b == 0:
        return True
    base = max(abs(a), abs(b), 1.0)
    return abs(a - b) / base * 100 <= tolerance_pct


def _emp_key(row: dict) -> str | None:
    """Normalise employee identifier — tries code, emp_id, sr_no in order."""
    val = _get(row, "code", "emp_id", "sr_no", "employee_code", "emp_code")
    return str(val).strip() if val is not None else None


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def _load_extracted_rows(db, session_id: str, doc_type: str) -> list[dict]:
    """
    Fetch extracted JSON rows for a specific doc_type within a session.
    Checks DocumentExtractedData (generic JSON store) first; falls back to
    the typed SalarySheet table for salary_sheet doc_type.
    """
    uploads = (
        db.query(DocumentUpload)
        .filter(
            DocumentUpload.session_id == session_id,
            DocumentUpload.doc_type == doc_type,
        )
        .all()
    )

    rows: list[dict] = []

    for upload in uploads:
        # Try generic extracted data (attendance_sheet, ot_sheet always land here)
        generic = (
            db.query(DocumentExtractedData)
            .filter(DocumentExtractedData.upload_id == upload.id)
            .first()
        )
        if generic and generic.extracted_rows:
            rows.extend(generic.extracted_rows)
            continue

        # Fallback for salary_sheet: read from typed SalarySheet table
        if doc_type == "salary_sheet":
            typed_rows = (
                db.query(SalarySheet)
                .filter(SalarySheet.upload_id == upload.id)
                .all()
            )
            for r in typed_rows:
                rows.append({
                    "code": r.emp_id,
                    "emp_id": r.emp_id,
                    "name": r.emp_name,
                    "emp_name": r.emp_name,
                    "gross_salary": r.gross_salary,
                    "net_salary": r.net_salary,
                    "basic_salary": r.basic_salary,
                    "deductions": r.deductions,
                    "month_year": r.month_year,
                })

    return rows


# ---------------------------------------------------------------------------
# Manual rule checks
# ---------------------------------------------------------------------------

def _check_attendance_match(
    salary_rows: list[dict],
    attendance_rows: list[dict],
    rule_name: str,
) -> list[dict]:
    """
    For each employee: compare total days, actual days, incentive days
    between salary sheet and attendance register.
    """
    results: list[dict] = []

    attendance_by_code: dict[str, dict] = {}
    for row in attendance_rows:
        key = _emp_key(row)
        if key:
            attendance_by_code[key] = row

    if not attendance_rows:
        # No attendance sheet uploaded — warn all salary employees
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
                "message": "Attendance register not uploaded — cannot verify attendance days.",
            })
        return results

    for row in salary_rows:
        key = _emp_key(row)
        if not key:
            continue

        emp_name = str(_get(row, "name", "emp_name") or "")
        att_row = attendance_by_code.get(key)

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

        # Total days
        sal_total = _to_float(_get(row, "total", "total_days"))
        att_total = _to_float(_get(att_row, "total_days", "total"))
        if sal_total is not None and att_total is not None:
            if abs(sal_total - att_total) > 0:
                mismatches.append(
                    f"total_days: salary={sal_total} vs attendance={att_total}"
                )

        # Actual / paid days
        sal_actual = _to_float(_get(row, "actual_day_s", "actual_days", "actual_paid_days"))
        att_actual = _to_float(_get(att_row, "actual_paid_days", "actual_days", "actual_day_s"))
        if sal_actual is not None and att_actual is not None:
            if abs(sal_actual - att_actual) > 0:
                mismatches.append(
                    f"actual_days: salary={sal_actual} vs attendance={att_actual}"
                )

        # Incentive days
        sal_inc = _to_float(_get(row, "incentive", "incentive_days"))
        att_inc = _to_float(_get(att_row, "incentive_days", "incentive"))
        if sal_inc is not None and att_inc is not None:
            if abs(sal_inc - att_inc) > 0:
                mismatches.append(
                    f"incentive_days: salary={sal_inc} vs attendance={att_inc}"
                )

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


def _check_ot_match(
    salary_rows: list[dict],
    ot_rows: list[dict],
    rule_name: str,
    tolerance_pct: float = 1.0,
) -> list[dict]:
    """
    For each employee: compare OT hours and OT amount between
    salary sheet and OT register.
    """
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
            sal_ot_hours = _to_float(_get(row, "total_ot_hours", "ot_hours"))
            sal_ot_amount = _to_float(_get(row, "ot_earn", "ot_amount"))
            # If no OT data in salary either, skip
            if (sal_ot_hours is None or sal_ot_hours == 0) and (sal_ot_amount is None or sal_ot_amount == 0):
                continue
            results.append({
                "emp_id": key,
                "emp_name": str(_get(row, "name", "emp_name") or ""),
                "rule_key": "ot_match",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "OT register not uploaded — cannot verify OT hours and amount.",
            })
        return results

    for row in salary_rows:
        key = _emp_key(row)
        if not key:
            continue

        emp_name = str(_get(row, "name", "emp_name") or "")
        ot_row = ot_by_code.get(key)

        sal_ot_hours = _to_float(_get(row, "total_ot_hours", "ot_hours"))
        sal_ot_amount = _to_float(_get(row, "ot_earn", "ot_amount"))

        # Skip employees with zero OT in both sheets
        if (sal_ot_hours is None or sal_ot_hours == 0) and (sal_ot_amount is None or sal_ot_amount == 0):
            if ot_row is None:
                continue
            ot_hours_val = _to_float(_get(ot_row, "total_ot_hours", "ot_hours"))
            ot_amount_val = _to_float(_get(ot_row, "ot_amount", "ot_earn"))
            if (ot_hours_val is None or ot_hours_val == 0) and (ot_amount_val is None or ot_amount_val == 0):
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

        ot_hours_val = _to_float(_get(ot_row, "total_ot_hours", "ot_hours"))
        ot_amount_val = _to_float(_get(ot_row, "ot_amount", "ot_earn"))

        mismatches: list[str] = []

        if sal_ot_hours is not None and ot_hours_val is not None:
            if not _within_tolerance(sal_ot_hours, ot_hours_val, tolerance_pct):
                mismatches.append(
                    f"ot_hours: salary={sal_ot_hours} vs OT register={ot_hours_val}"
                )

        if sal_ot_amount is not None and ot_amount_val is not None:
            if not _within_tolerance(sal_ot_amount, ot_amount_val, tolerance_pct):
                mismatches.append(
                    f"ot_amount: salary={sal_ot_amount} vs OT register={ot_amount_val}"
                )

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


def _check_epfo_12_percent(
    salary_rows: list[dict],
    rule_name: str,
    tolerance_pct: float = 0.5,
) -> list[dict]:
    """
    For each employee: verify EPFO deduction == 12% of EPFO wages.
    """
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
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "epfo_12_percent",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO wages and EPFO amount fields not found in salary sheet row.",
            })
            continue

        if epfo_wages is None:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "epfo_12_percent",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO wages field missing — cannot verify 12% rule.",
            })
            continue

        if epfo_amount is None:
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "epfo_12_percent",
                "rule_name": rule_name,
                "status": "WARN",
                "message": "EPFO deduction field missing — cannot verify 12% rule.",
            })
            continue

        expected = round(epfo_wages * 0.12, 2)

        if _within_tolerance(epfo_amount, expected, tolerance_pct):
            actual_pct = (epfo_amount / epfo_wages * 100) if epfo_wages else 0
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "epfo_12_percent",
                "rule_name": rule_name,
                "status": "PASS",
                "message": (
                    f"EPFO={epfo_amount} is {actual_pct:.2f}% of wages={epfo_wages} "
                    f"(expected={expected})."
                ),
            })
        else:
            actual_pct = (epfo_amount / epfo_wages * 100) if epfo_wages else 0
            results.append({
                "emp_id": key,
                "emp_name": emp_name,
                "rule_key": "epfo_12_percent",
                "rule_name": rule_name,
                "status": "FAIL",
                "message": (
                    f"EPFO={epfo_amount} ({actual_pct:.2f}%) does not match 12% of "
                    f"epfo_wages={epfo_wages} (expected={expected})."
                ),
            })

    return results


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def _aggregate(results: list[dict]) -> dict:
    emp_set: set[str] = set()
    pass_count = fail_count = warn_count = 0

    emp_issues: dict[str, dict] = defaultdict(lambda: {
        "emp_name": "",
        "PASS": 0,
        "FAIL": 0,
        "WARN": 0,
        "issues": [],
    })

    for r in results:
        emp_id = r["emp_id"]
        emp_set.add(emp_id)
        emp_issues[emp_id]["emp_name"] = r["emp_name"]
        emp_issues[emp_id][r["status"]] += 1

        if r["status"] in ("FAIL", "WARN"):
            emp_issues[emp_id]["issues"].append({
                "rule_key": r["rule_key"],
                "rule_name": r["rule_name"],
                "status": r["status"],
                "message": r.get("message", ""),
            })

        if r["status"] == "PASS":
            pass_count += 1
        elif r["status"] == "FAIL":
            fail_count += 1
        else:
            warn_count += 1

    employees_with_issues = [
        {
            "emp_id": eid,
            "emp_name": data["emp_name"],
            "fail_count": data["FAIL"],
            "warn_count": data["WARN"],
            "pass_count": data["PASS"],
            "issues": data["issues"],
        }
        for eid, data in emp_issues.items()
        if data["FAIL"] > 0 or data["WARN"] > 0
    ]
    employees_with_issues.sort(
        key=lambda e: (e["fail_count"], e["warn_count"]), reverse=True
    )

    return {
        "total_employees": len(emp_set),
        "pass_count": pass_count,
        "fail_count": fail_count,
        "warn_count": warn_count,
        "clean_employees": len(emp_set) - len(employees_with_issues),
        "employees_with_issues": employees_with_issues,
    }


# ---------------------------------------------------------------------------
# Gemini summary
# ---------------------------------------------------------------------------

def _generate_gemini_summary(agg: dict) -> str:
    if not settings.gemini_api_key:
        return (
            f"Audit complete. {agg['total_employees']} employees reviewed. "
            f"Pass: {agg['pass_count']}, Fail: {agg['fail_count']}, Warn: {agg['warn_count']}. "
            "Gemini API key not configured — automated summary unavailable."
        )

    try:
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash",
            google_api_key=settings.gemini_api_key,
            temperature=0.3,
            max_tokens=1024,
        )

        payload = {
            "total_employees": agg["total_employees"],
            "pass_count": agg["pass_count"],
            "fail_count": agg["fail_count"],
            "warn_count": agg["warn_count"],
            "clean_employees": agg["clean_employees"],
            "employees_with_issues": agg["employees_with_issues"][:50],
        }

        import json
        messages = [
            SystemMessage(content=GEMINI_REPORT_SYSTEM),
            HumanMessage(content=f"Audit results:\n{json.dumps(payload, indent=2)}"),
        ]

        response = llm.invoke(messages)
        return str(response.content)

    except Exception as exc:
        return (
            f"Automated summary generation failed: {exc}. "
            f"Manual review required. Stats: {agg['total_employees']} employees, "
            f"{agg['fail_count']} failures, {agg['warn_count']} warnings."
        )


# ---------------------------------------------------------------------------
# DB persistence
# ---------------------------------------------------------------------------

def _save_results(db, session_id: str, upload_id: int | None, results: list[dict]) -> None:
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


def _save_report(
    db,
    session_id: str,
    company_id: int,
    agg: dict,
    summary: str,
    full_results: list[dict],
) -> AuditReport:
    existing = (
        db.query(AuditReport)
        .filter(AuditReport.session_id == session_id)
        .first()
    )
    if existing:
        existing.total_employees = agg["total_employees"]
        existing.pass_count = agg["pass_count"]
        existing.fail_count = agg["fail_count"]
        existing.warn_count = agg["warn_count"]
        existing.summary = summary
        existing.full_results = full_results
        existing.generated_at = datetime.utcnow()
        db.commit()
        db.refresh(existing)
        return existing

    report = AuditReport(
        session_id=session_id,
        company_id=company_id,
        total_employees=agg["total_employees"],
        pass_count=agg["pass_count"],
        fail_count=agg["fail_count"],
        warn_count=agg["warn_count"],
        summary=summary,
        full_results=full_results,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/{session_id}/run")
def run_audit(session_id: str):
    """
    Run the full manual audit for a session:
    1. Load extracted rows from DB for salary_sheet, attendance_sheet, ot_sheet
    2. Execute 3 manual rule checks (no LLM)
    3. Aggregate results
    4. Generate executive summary via Gemini
    5. Save AuditResult rows + AuditReport to DB
    6. Return full report JSON
    """
    db = SessionLocal()
    try:
        # Verify session exists
        any_upload = (
            db.query(DocumentUpload)
            .filter(DocumentUpload.session_id == session_id)
            .first()
        )
        if not any_upload:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found.")

        company_id: int = any_upload.company_id

        # Load extracted data per doc type
        salary_rows = _load_extracted_rows(db, session_id, "salary_sheet")
        attendance_rows = _load_extracted_rows(db, session_id, "attendance_sheet")
        ot_rows = _load_extracted_rows(db, session_id, "ot_sheet")

        if not salary_rows:
            raise HTTPException(
                status_code=422,
                detail="No salary sheet data found for this session. Ensure extraction completed successfully.",
            )

        # Load active rules to get correct rule names
        db_rules = (
            db.query(AuditRule)
            .filter(
                AuditRule.company_id == company_id,
                AuditRule.is_active == True,
            )
            .all()
        )
        rule_name_map = {r.rule_key: r.rule_name for r in db_rules}

        tolerance_ot = 1.0
        tolerance_epfo = 0.5
        for r in db_rules:
            cfg = r.rule_config or {}
            if r.rule_key == "ot_match":
                tolerance_ot = float(cfg.get("tolerance_pct", 1.0))
            elif r.rule_key == "epfo_12_percent":
                tolerance_epfo = float(cfg.get("tolerance_pct", 0.5))

        # Run 3 manual checks
        all_results: list[dict] = []
        all_results += _check_attendance_match(
            salary_rows,
            attendance_rows,
            rule_name_map.get("attendance_match", "Attendance Match"),
        )
        all_results += _check_ot_match(
            salary_rows,
            ot_rows,
            rule_name_map.get("ot_match", "OT Hours & Amount Match"),
            tolerance_pct=tolerance_ot,
        )
        all_results += _check_epfo_12_percent(
            salary_rows,
            rule_name_map.get("epfo_12_percent", "12% EPFO Verify"),
            tolerance_pct=tolerance_epfo,
        )

        # Determine a representative upload_id for the salary sheet (FK)
        salary_upload = (
            db.query(DocumentUpload)
            .filter(
                DocumentUpload.session_id == session_id,
                DocumentUpload.doc_type == "salary_sheet",
            )
            .first()
        )
        upload_id = salary_upload.id if salary_upload else any_upload.id

        # Clear previous audit results for this session (re-run support)
        db.query(AuditResult).filter(AuditResult.session_id == session_id).delete()

        # Save new results
        _save_results(db, session_id, upload_id, all_results)
        db.commit()

        # Aggregate
        agg = _aggregate(all_results)

        # Generate Gemini summary
        summary = _generate_gemini_summary(agg)

        # Save report
        report = _save_report(db, session_id, company_id, agg, summary, all_results)

        return {
            "session_id": session_id,
            "stats": {
                "total": report.total_employees,
                "pass": report.pass_count,
                "fail": report.fail_count,
                "warn": report.warn_count,
            },
            "summary": report.summary,
            "results": all_results,
            "generated_at": report.generated_at.isoformat(),
        }

    finally:
        db.close()
