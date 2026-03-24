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
        # Parallel branch results (accumulated by Annotated[list, add])
        "parallel_results": [],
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
