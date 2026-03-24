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
