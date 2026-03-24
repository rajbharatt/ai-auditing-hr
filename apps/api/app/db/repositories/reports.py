from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import AuditReport, AuditResult


class AuditResultsRepository(BaseRepository[AuditResult]):
    def __init__(self, db: Session):
        super().__init__(AuditResult, db)

    def get_by_session(self, session_id: str) -> list[AuditResult]:
        return (
            self.db.query(AuditResult)
            .filter(AuditResult.session_id == session_id)
            .all()
        )


class ReportRepository(BaseRepository[AuditReport]):
    def __init__(self, db: Session):
        super().__init__(AuditReport, db)

    def get_by_session(self, session_id: str) -> AuditReport | None:
        return (
            self.db.query(AuditReport)
            .filter(AuditReport.session_id == session_id)
            .first()
        )
