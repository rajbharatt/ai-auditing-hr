from typing import TypedDict, Optional, Annotated
from operator import add


class SingleDocState(TypedDict):
    """
    State for one document agent run (classify → parse → extract).
    Used as sub-state when the orchestrator fans out to 3 parallel branches.
    """
    # ── Inputs (set by orchestrator before dispatching) ────────────
    file_path: str
    upload_id: int
    company_id: int

    # ── Classify outputs ───────────────────────────────────────────
    file_format: str    # pdf | xlsx | xls | csv | docx | image
    doc_type: str       # pf_challan | salary_sheet | payment_receipt | unknown

    # ── Parse outputs ──────────────────────────────────────────────
    raw_content: str         # Markdown text from Docling (PDF/DOCX/image path)
    raw_rows: list[dict]     # Pre-parsed rows from pandas (Excel fast-path)

    # ── Extract outputs ────────────────────────────────────────────
    extracted_rows: list[dict]
    schema_columns: list[str]

    # ── Control ────────────────────────────────────────────────────
    errors: Annotated[list[str], add]   # add = append, not overwrite
    status: str             # running | complete | failed
    current_node: str


class HRAuditState(TypedDict):
    """
    Master state for the full multi-agent pipeline.
    Populated by join node after all 3 doc agents complete.
    Used by audit agent and report agent.
    """
    session_id: str
    company_id: int
    file_paths: list[str]
    upload_ids: list[int]

    # Accumulated results from parallel process_document branches (via Send API)
    parallel_results: Annotated[list, add]

    # Populated after join node
    salary_rows: list[dict]
    pf_rows: list[dict]
    receipt_rows: list[dict]
    attendance_rows: list[dict]
    ot_rows: list[dict]
    doc_upload_ids: dict[str, int]  # {"salary_sheet": 5, "pf_challan": 6, ...}

    # Audit outputs
    audit_rules: list[dict]
    audit_results: list[dict]

    # Report outputs
    report_id: Optional[int]
    report_summary: str

    # Control
    errors: Annotated[list[str], add]
    status: str
    current_node: str
