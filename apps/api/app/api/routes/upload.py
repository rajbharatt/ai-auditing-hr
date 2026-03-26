import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, BackgroundTasks, HTTPException, Depends, Form
import aiofiles

from ...config import settings
from ...api.dependencies import get_upload_repo
from ...db.repositories.upload import UploadRepository
from ...db.repositories.extracted_data import (
    PFChallanRepository,
    SalarySheetRepository,
    PaymentReceiptRepository,
)
from ...agents.graph import hr_pipeline
from ...agents.pipeline import build_initial_state
from ...agents.state import SingleDocState
from ...agents.document_agent.graph import document_agent
from ...agents.document_agent.nodes.classifier import classify_node
from ...schemas.upload import (
    UploadSessionResponse,
    UploadStatusResponse,
    ProcessSessionResponse,
    ExtractedDocumentResponse,
)
from ...db.database import SessionLocal
from ...db.models import PFChallan, SalarySheet, PaymentReceipt, DocumentExtractedData

router = APIRouter(prefix="/api", tags=["Upload"])

# In-memory status tracking (suitable for single-user POC)
# Key: session_id → Value: status dict
_pipeline_status: dict[str, dict] = {}

EXTRACTED_REPO_MAP = {
    "pf_challan": PFChallanRepository,
    "salary_sheet": SalarySheetRepository,
    "payment_receipt": PaymentReceiptRepository,
}

EXTRACTED_MODEL_MAP = {
    "pf_challan": PFChallan,
    "salary_sheet": SalarySheet,
    "payment_receipt": PaymentReceipt,
}


def _build_upload_payload(upload) -> dict:
    return {
        "id": upload.id,
        "filename": upload.original_filename,
        "doc_type": upload.doc_type or "unknown",
        "status": upload.status or "processing",
    }


def _serialize_table_rows(model, rows: list) -> tuple[list[str], list[dict]]:
    columns = [column.name for column in model.__table__.columns if column.name not in ("id", "upload_id")]
    serialized_rows: list[dict] = []
    for row in rows:
        serialized_rows.append({column: getattr(row, column) for column in columns})
    return columns, serialized_rows


def _infer_columns_from_rows(rows: list[dict]) -> list[str]:
    if not rows:
        return []
    columns: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)
    return columns


@router.post("/upload", response_model=UploadSessionResponse)
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile],
    company_id: int = Form(...),
    upload_repo: UploadRepository = Depends(get_upload_repo),
):
    """
    Accept 1 or more HR document files.
    Files are saved to disk, DB records created, and classified synchronously.
    Returns session_id along with classification results.
    """
    if len(files) == 0:
        raise HTTPException(
            status_code=400,
            detail="At least 1 file required.",
        )

    session_id = str(uuid.uuid4())
    classified_uploads = []
    
    dest_dir = Path(settings.upload_dir) / session_id
    dest_dir.mkdir(parents=True, exist_ok=True)

    files_data = []

    for file in files:
        dest_path = dest_dir / file.filename

        # Save file to disk
        async with aiofiles.open(dest_path, "wb") as f:
            content = await file.read()
            await f.write(content)

        # Create DB record instantly (pending state)
        upload = upload_repo.create({
            "company_id":        company_id,
            "session_id":        session_id,
            "original_filename": file.filename,
            "file_path":         str(dest_path),
            "doc_type":          "classifying...",
            "status":            "processing",
        })

        classified_uploads.append({
            "id": upload.id,
            "filename": file.filename,
            "doc_type": "classifying...",
            "status": "processing"
        })
        
        files_data.append({"id": upload.id, "file_path": str(dest_path)})

    # Initialize tracking memory with the pending files
    _pipeline_status[session_id] = {
        "status":       "classifying",
        "current_node": "upload",
        "uploads":      classified_uploads,
        "errors":       [],
    }

    # Dispatch background classification task
    background_tasks.add_task(_run_classification_background, session_id, files_data)

    return {
        "session_id": session_id,
        "status":     "uploaded",
        "uploads":    classified_uploads,
    }

def _run_classification_background(session_id: str, files_data: list[dict]):
    """Processes classification independently so the user doesn't wait"""
    try:
        with SessionLocal() as db:
            upload_repo = UploadRepository(db)
            
            for f in files_data:
                state = SingleDocState(file_path=f["file_path"])
                res = classify_node(state)
                doc_type = res.get("doc_type", "unknown")
                status = res.get("status", "processed")
                
                # Update DB
                upload_repo.update(f["id"], {"doc_type": doc_type, "status": status})
                
                # Update Memory for polling
                if session_id in _pipeline_status:
                    for u in _pipeline_status[session_id]["uploads"]:
                        if u["id"] == f["id"]:
                            u["doc_type"] = doc_type
                            u["status"] = status
                            
            if session_id in _pipeline_status:
                _pipeline_status[session_id]["status"] = "classified"
                
    except Exception as e:
        if session_id in _pipeline_status:
            _pipeline_status[session_id]["status"] = "failed"
            _pipeline_status[session_id]["errors"].append(str(e))


def _run_document_extraction_background(session_id: str, files_data: list[dict]) -> None:
    """
    Process one document at a time for predictable progress tracking.
    Reuses the existing document agent graph (classify -> parse -> extract).
    """
    errors: list[str] = []

    try:
        with SessionLocal() as db:
            upload_repo = UploadRepository(db)

            for file_data in files_data:
                upload_id = file_data["id"]
                upload = upload_repo.get(upload_id)
                if not upload:
                    errors.append(f"Upload not found: {upload_id}")
                    continue

                upload_repo.update(upload_id, {"status": "processing"})

                if session_id in _pipeline_status:
                    for tracked_upload in _pipeline_status[session_id]["uploads"]:
                        if tracked_upload["id"] == upload_id:
                            tracked_upload["status"] = "processing"
                            _pipeline_status[session_id]["current_node"] = f"extract:{upload.original_filename}"
                            break

                state: SingleDocState = {
                    "file_path": upload.file_path,
                    "upload_id": upload_id,
                    "company_id": upload.company_id,
                    "errors": [],
                    "status": "running",
                    "current_node": "classify",
                }

                result = document_agent.invoke(state)
                result_status = result.get("status", "complete")
                result_doc_type = result.get("doc_type", upload.doc_type or "unknown")
                result_errors = result.get("errors", [])

                if result_status == "failed":
                    upload_repo.update(upload_id, {"status": "failed", "doc_type": result_doc_type})
                    errors.extend([f"{upload.original_filename}: {err}" for err in result_errors])
                else:
                    # extractor node already writes rows to db and may set status; this keeps
                    # status reliable even if extraction returns zero rows.
                    upload_repo.update(upload_id, {"status": "complete", "doc_type": result_doc_type})

                if session_id in _pipeline_status:
                    for tracked_upload in _pipeline_status[session_id]["uploads"]:
                        if tracked_upload["id"] == upload_id:
                            tracked_upload["status"] = "failed" if result_status == "failed" else "complete"
                            tracked_upload["doc_type"] = result_doc_type
                            break

            if session_id in _pipeline_status:
                _pipeline_status[session_id]["status"] = "complete"
                _pipeline_status[session_id]["current_node"] = "extract:done"
                if errors:
                    _pipeline_status[session_id]["errors"].extend(errors)
    except Exception as e:
        if session_id in _pipeline_status:
            _pipeline_status[session_id]["status"] = "failed"
            _pipeline_status[session_id]["current_node"] = "extract:error"
            _pipeline_status[session_id]["errors"].append(str(e))


async def _run_pipeline_background(
    session_id: str,
    company_id: int,
    file_paths: list[str],
    upload_ids: list[int],
) -> None:
    """Background task: runs the full LangGraph pipeline."""
    initial_state = build_initial_state(session_id, company_id, file_paths, upload_ids)

    try:
        result = await hr_pipeline.ainvoke(initial_state)
        _pipeline_status[session_id] = {
            "status":       result.get("status", "complete"),
            "current_node": "done",
            "report_id":    result.get("report_id"),
            "errors":       result.get("errors", []),
        }
    except Exception as e:
        _pipeline_status[session_id] = {
            "status":       "failed",
            "current_node": "error",
            "error":        str(e),
            "errors":       [str(e)],
        }


@router.get("/upload/{session_id}/status", response_model=UploadStatusResponse)
def get_upload_status(session_id: str):
    """Poll this endpoint every 2 seconds to track pipeline progress."""
    status = _pipeline_status.get(session_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return status


@router.post("/upload/{session_id}/process", response_model=ProcessSessionResponse)
def process_uploaded_documents(
    session_id: str,
    background_tasks: BackgroundTasks,
    upload_repo: UploadRepository = Depends(get_upload_repo),
):
    uploads = upload_repo.get_by_session(session_id)
    if not uploads:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    if any((upload.doc_type or "") == "classifying..." for upload in uploads):
        raise HTTPException(status_code=409, detail="Please wait until all documents are classified.")

    existing_status = _pipeline_status.get(session_id, {})
    if existing_status.get("status") == "processing":
        return {
            "session_id": session_id,
            "status": "processing",
            "current_node": existing_status.get("current_node", "extract"),
            "errors": existing_status.get("errors", []),
            "uploads": existing_status.get("uploads", []),
        }

    upload_payloads = []
    for upload in uploads:
        upload_repo.update(upload.id, {"status": "processing"})
        payload = _build_upload_payload(upload)
        payload["status"] = "processing"
        upload_payloads.append(payload)
    _pipeline_status[session_id] = {
        "status": "processing",
        "current_node": "extract",
        "uploads": upload_payloads,
        "errors": [],
    }

    files_data = [
        {
            "id": upload.id,
        }
        for upload in uploads
    ]
    background_tasks.add_task(_run_document_extraction_background, session_id, files_data)

    return {
        "session_id": session_id,
        "status": "processing",
        "current_node": "extract",
        "errors": [],
        "uploads": upload_payloads,
    }


@router.get("/upload/{session_id}/documents/{upload_id}/extracted", response_model=ExtractedDocumentResponse)
def get_extracted_document_data(
    session_id: str,
    upload_id: int,
    upload_repo: UploadRepository = Depends(get_upload_repo),
):
    upload = upload_repo.get(upload_id)
    if not upload or upload.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Upload {upload_id} not found in session {session_id}")

    repo_class = EXTRACTED_REPO_MAP.get(upload.doc_type or "")
    model = EXTRACTED_MODEL_MAP.get(upload.doc_type or "")

    if repo_class and model:
        repo = repo_class(upload_repo.db)
        rows = repo.get_by_upload(upload_id)
        columns, serialized_rows = _serialize_table_rows(model, rows)
        if serialized_rows:
            return {
                "session_id": session_id,
                "upload_id": upload.id,
                "filename": upload.original_filename,
                "doc_type": upload.doc_type,
                "status": upload.status or "processing",
                "columns": columns,
                "rows": serialized_rows,
                "row_count": len(serialized_rows),
            }

    generic_extracted = (
        upload_repo.db.query(DocumentExtractedData)
        .filter(DocumentExtractedData.upload_id == upload_id)
        .first()
    )
    if generic_extracted:
        generic_rows = generic_extracted.extracted_rows or []
        generic_columns = generic_extracted.schema_columns or _infer_columns_from_rows(generic_rows)
        return {
            "session_id": session_id,
            "upload_id": upload.id,
            "filename": upload.original_filename,
            "doc_type": upload.doc_type or "unknown",
            "status": generic_extracted.status or upload.status or "processing",
            "columns": generic_columns,
            "rows": generic_rows,
            "row_count": len(generic_rows),
        }

    return {
        "session_id": session_id,
        "upload_id": upload.id,
        "filename": upload.original_filename,
        "doc_type": upload.doc_type or "unknown",
        "status": upload.status or "processing",
        "columns": [],
        "rows": [],
        "row_count": 0,
    }
