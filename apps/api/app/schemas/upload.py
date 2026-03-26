from pydantic import BaseModel
from typing import Optional


class ClassifiedDocument(BaseModel):
    id: int
    filename: str
    doc_type: str
    status: str

class UploadSessionResponse(BaseModel):
    session_id: str
    status: str
    uploads: list[ClassifiedDocument]


class UploadStatusResponse(BaseModel):
    status: str
    current_node: str = ""
    report_id: Optional[int] = None
    errors: list[str] = []
    uploads: list[ClassifiedDocument] = []


class ProcessSessionResponse(BaseModel):
    session_id: str
    status: str
    current_node: str = ""
    errors: list[str] = []
    uploads: list[ClassifiedDocument] = []


class ExtractedDocumentResponse(BaseModel):
    session_id: str
    upload_id: int
    filename: str
    doc_type: str
    status: str
    columns: list[str]
    rows: list[dict]
    row_count: int
