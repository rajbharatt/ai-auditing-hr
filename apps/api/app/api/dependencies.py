from fastapi import Depends
from sqlalchemy.orm import Session
from ..db.database import get_db
from ..db.repositories.upload import UploadRepository
from ..db.repositories.rules import AuditRulesRepository
from ..db.repositories.reports import ReportRepository


def get_upload_repo(db: Session = Depends(get_db)) -> UploadRepository:
    return UploadRepository(db)


def get_rules_repo(db: Session = Depends(get_db)) -> AuditRulesRepository:
    return AuditRulesRepository(db)


def get_report_repo(db: Session = Depends(get_db)) -> ReportRepository:
    return ReportRepository(db)
