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
