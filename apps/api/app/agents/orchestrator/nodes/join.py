from ....agents.state import HRAuditState


def join_node(state: HRAuditState) -> dict:
    """
    After all parallel document_agent branches complete, LangGraph
    accumulates their results in state. The join node:

    1. Reads all parallel results from state
    2. Routes rows into named fields: salary_rows, pf_rows, receipt_rows
    3. Builds doc_upload_ids map used by audit agent for FK references
    4. Collects any errors from individual doc agents
    5. Warns if any expected doc type is missing

    After this node, the audit agent has all data it needs.
    """
    salary_rows:     list[dict] = []
    pf_rows:         list[dict] = []
    receipt_rows:    list[dict] = []
    attendance_rows: list[dict] = []
    ot_rows:         list[dict] = []
    doc_upload_ids:  dict[str, int] = {}
    all_errors:      list[str] = []

    # LangGraph accumulates parallel branch results as a list in state
    # The key depends on how results are returned from process_document node
    parallel_results = state.get("parallel_results", [])

    for result in parallel_results:
        doc_type  = result.get("doc_type", "unknown")
        rows      = result.get("extracted_rows", [])
        upload_id = result.get("upload_id")
        errors    = result.get("errors", [])
        status    = result.get("status", "")

        # Collect errors from each doc agent
        all_errors.extend(errors)

        # Map upload_id by doc_type for FK usage in audit results
        if doc_type != "unknown" and upload_id:
            doc_upload_ids[doc_type] = upload_id

        # Route extracted rows to named fields
        if doc_type == "salary_sheet":
            salary_rows = rows
        elif doc_type == "pf_challan":
            pf_rows = rows
        elif doc_type == "payment_receipt":
            receipt_rows = rows
        elif doc_type == "attendance_sheet":
            attendance_rows = rows
        elif doc_type == "ot_sheet":
            ot_rows = rows
        elif status == "failed":
            all_errors.append(
                f"Document agent failed for upload_id={upload_id}: "
                f"{errors[0] if errors else 'unknown error'}"
            )

    # Warn on missing doc types — audit will still run with available data
    if not salary_rows:
        all_errors.append("WARNING: No salary sheet data — some rules may be skipped")
    if not pf_rows:
        all_errors.append("WARNING: No PF challan data — PF rules will be skipped")
    if not receipt_rows:
        all_errors.append("WARNING: No payment receipt data — date rules will be skipped")

    return {
        "salary_rows":     salary_rows,
        "pf_rows":         pf_rows,
        "receipt_rows":    receipt_rows,
        "attendance_rows": attendance_rows,
        "ot_rows":         ot_rows,
        "doc_upload_ids":  doc_upload_ids,
        "errors":          all_errors,
        "current_node":    "join",
    }
