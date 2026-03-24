from langgraph.constants import Send
from ....agents.state import HRAuditState


def fanout_node(state: HRAuditState) -> list[Send]:
    """
    Dispatch one document_agent invocation per uploaded file.
    LangGraph runs all Send() calls in parallel.

    Each Send() creates an independent SingleDocState for that file.
    Results accumulate in HRAuditState.parallel_results (list) before join runs.
    """
    sends = []

    for file_path, upload_id in zip(state["file_paths"], state["upload_ids"]):
        sends.append(
            Send(
                "process_document",   # Must match node name registered in master graph
                {
                    "file_path":       file_path,
                    "upload_id":       upload_id,
                    "company_id":      state["company_id"],
                    # Initial empty state for each doc agent
                    "file_format":     "",
                    "doc_type":        "",
                    "raw_content":     "",
                    "raw_rows":        [],
                    "extracted_rows":  [],
                    "schema_columns":  [],
                    "errors":          [],
                    "status":          "running",
                    "current_node":    "",
                },
            )
        )

    return sends
