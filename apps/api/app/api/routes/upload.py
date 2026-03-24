import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, BackgroundTasks, HTTPException, Depends, Form
import aiofiles

from ...config import settings
from ...api.dependencies import get_upload_repo
from ...db.repositories.upload import UploadRepository
from ...agents.graph import hr_pipeline
from ...agents.pipeline import build_initial_state
from ...agents.state import SingleDocState
from ...agents.document_agent.nodes.classifier import classify_node
from ...schemas.upload import UploadSessionResponse, UploadStatusResponse
from ...db.database import SessionLocal

router = APIRouter(prefix="/api", tags=["Upload"])

# In-memory status tracking (suitable for single-user POC)
# Key: session_id → Value: status dict
_pipeline_status: dict[str, dict] = {}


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
