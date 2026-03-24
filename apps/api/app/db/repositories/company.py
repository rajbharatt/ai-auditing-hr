from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import Company


class CompanyRepository(BaseRepository[Company]):
    def __init__(self, db: Session):
        super().__init__(Company, db)

    def get_by_code(self, code: str) -> Company | None:
        return self.db.query(Company).filter(Company.code == code).first()
