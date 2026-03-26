import json
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage, SystemMessage
from ....agents.state import HRAuditState
from ....config import settings
from ....db.database import SessionLocal
from ....db.models import AuditReport

REPORT_SYSTEM_PROMPT = """You are a senior HR compliance report writer for Indian companies.

Write a professional executive summary of an HR audit.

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
            "report_id": None,
            "report_summary": "Aggregation data missing — report could not be generated",
            "status": "failed",
            "current_node": "write_report",
        }

    issues_for_llm = {
        "total_employees": agg.get("total_employees", 0),
        "pass_count": agg.get("pass_count", 0),
        "fail_count": agg.get("fail_count", 0),
        "warn_count": agg.get("warn_count", 0),
        "clean_employees": agg.get("clean_employees", 0),
        "employees_with_issues": agg.get("employees_with_issues", [])[:50],
    }

    summary = _generate_summary(issues_for_llm)
    report_id = _save_report(state, agg, summary)

    return {
        "report_id": report_id,
        "report_summary": summary,
        "status": "complete",
        "current_node": "write_report",
    }


def _generate_summary(payload: dict) -> str:
    if not settings.gemini_api_key:
        agg = payload
        return (
            f"Audit complete. {agg.get('total_employees', 0)} employees reviewed. "
            f"Pass: {agg.get('pass_count', 0)}, Fail: {agg.get('fail_count', 0)}, "
            f"Warn: {agg.get('warn_count', 0)}. "
            "Gemini API key not configured — automated summary unavailable."
        )

    try:
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash",
            google_api_key=settings.gemini_api_key,
            temperature=0.3,
            max_tokens=1024,
        )
        messages = [
            SystemMessage(content=REPORT_SYSTEM_PROMPT),
            HumanMessage(content=f"Audit results:\n{json.dumps(payload, indent=2)}"),
        ]
        response = llm.invoke(messages)
        return str(response.content)

    except Exception as e:
        agg = payload
        return (
            f"Automated summary generation failed: {str(e)}. "
            f"Manual review required. "
            f"Stats: {agg.get('total_employees', 0)} employees, "
            f"{agg.get('fail_count', 0)} failures, {agg.get('warn_count', 0)} warnings."
        )


def _save_report(state: HRAuditState, agg: dict, summary: str) -> int | None:
    db = SessionLocal()
    try:
        report = AuditReport(
            session_id=state["session_id"],
            company_id=state["company_id"],
            total_employees=agg.get("total_employees", 0),
            pass_count=agg.get("pass_count", 0),
            fail_count=agg.get("fail_count", 0),
            warn_count=agg.get("warn_count", 0),
            summary=summary,
            full_results=state.get("audit_results", []),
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
