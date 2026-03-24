from fastapi import APIRouter, Depends, HTTPException
from ...api.dependencies import get_report_repo
from ...db.repositories.reports import ReportRepository

router = APIRouter(prefix="/api/report", tags=["Reports"])


@router.get("/{session_id}")
def get_report(
    session_id: str,
    report_repo: ReportRepository = Depends(get_report_repo),
):
    """Fetch the completed audit report for a session."""
    report = report_repo.get_by_session(session_id)
    if not report:
        raise HTTPException(
            status_code=404,
            detail="Report not found — pipeline may still be running",
        )

    return {
        "session_id":    session_id,
        "stats": {
            "total": report.total_employees,
            "pass":  report.pass_count,
            "fail":  report.fail_count,
            "warn":  report.warn_count,
        },
        "summary":      report.summary,
        "results":      report.full_results,
        "generated_at": report.generated_at.isoformat(),
    }
