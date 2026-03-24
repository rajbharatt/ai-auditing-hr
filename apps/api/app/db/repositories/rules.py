from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import AuditRule


class AuditRulesRepository(BaseRepository[AuditRule]):
    def __init__(self, db: Session):
        super().__init__(AuditRule, db)

    def get_active_for_company(self, company_id: int) -> list[AuditRule]:
        return (
            self.db.query(AuditRule)
            .filter(
                AuditRule.company_id == company_id,
                AuditRule.is_active == True,
            )
            .order_by(AuditRule.id)
            .all()
        )
