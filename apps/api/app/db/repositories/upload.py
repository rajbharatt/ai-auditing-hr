from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import DocumentUpload


class UploadRepository(BaseRepository[DocumentUpload]):
    def __init__(self, db: Session):
        super().__init__(DocumentUpload, db)

    def get_by_session(self, session_id: str) -> list[DocumentUpload]:
        return (
            self.db.query(DocumentUpload)
            .filter(DocumentUpload.session_id == session_id)
            .all()
        )

    def set_status(self, upload_id: int, status: str) -> None:
        self.update(upload_id, {"status": status})

    def set_doc_type(self, upload_id: int, doc_type: str) -> None:
        self.update(upload_id, {"doc_type": doc_type})
