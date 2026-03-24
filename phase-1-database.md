# Phase 1 — Core Infrastructure: DB + Models + Repositories

> Goal: Database layer fully working with repository pattern. No agents, no API yet.
> Test: `pytest tests/test_phase1_db.py` — all pass. Seed script creates demo data.

---

## Why Repository Pattern

Each agent node needs to read/write DB. Without repositories, you get raw SQLAlchemy
queries scattered across agent code — hard to test, hard to swap DB later.

Repository pattern means:
- Agents call `repo.get_active_for_company(id)` — not `db.query(AuditRule).filter(...)`
- DB logic lives in one place
- You can mock repositories in tests without touching real DB

---

## 1.1 Database Engine — `app/db/database.py`

```python
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from typing import Generator
from ..config import settings


engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},  # Required for SQLite
    echo=False,  # Set True to log all SQL — useful for debugging
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency — yields a session, always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

---

## 1.2 ORM Models — `app/db/models.py`

```python
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean,
    Text, DateTime, ForeignKey, JSON
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


# ─────────────────────────────────────────
# Company + Rules
# ─────────────────────────────────────────

class Company(Base):
    __tablename__ = "companies"

    id         = Column(Integer, primary_key=True, index=True)
    name       = Column(String(200), nullable=False)
    code       = Column(String(50), unique=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    rules   = relationship("AuditRule", back_populates="company", cascade="all, delete")
    uploads = relationship("DocumentUpload", back_populates="company")


class AuditRule(Base):
    __tablename__ = "audit_rules"

    id          = Column(Integer, primary_key=True, index=True)
    company_id  = Column(Integer, ForeignKey("companies.id"), nullable=False)
    rule_key    = Column(String(100), nullable=False)
    rule_name   = Column(String(200), nullable=False)
    description = Column(Text)
    rule_config = Column(JSON)      # Flexible — no code change needed to add rules
    is_active   = Column(Boolean, default=True)

    company = relationship("Company", back_populates="rules")


# ─────────────────────────────────────────
# Uploads — one row per file
# ─────────────────────────────────────────

class DocumentUpload(Base):
    __tablename__ = "document_uploads"

    id                = Column(Integer, primary_key=True, index=True)
    company_id        = Column(Integer, ForeignKey("companies.id"), nullable=False)
    session_id        = Column(String(100), nullable=False, index=True)
    # session_id groups the 3 files uploaded together in one audit run
    original_filename = Column(String(300))
    file_path         = Column(String(500))
    doc_type          = Column(String(50))   # pf_challan | salary_sheet | payment_receipt
    status            = Column(String(20), default="processing")

    uploaded_at = Column(DateTime, default=datetime.utcnow)

    company       = relationship("Company", back_populates="uploads")
    audit_results = relationship("AuditResult", back_populates="upload")


# ─────────────────────────────────────────
# Extracted HR data — one table per doc type
# ─────────────────────────────────────────

class PFChallan(Base):
    __tablename__ = "pf_challans"

    id           = Column(Integer, primary_key=True)
    upload_id    = Column(Integer, ForeignKey("document_uploads.id"))
    emp_id       = Column(String(50), index=True)
    emp_name     = Column(String(200))
    basic_salary = Column(Float)
    employee_pf  = Column(Float)
    employer_pf  = Column(Float)
    uan_number   = Column(String(50))
    month_year   = Column(String(20))


class SalarySheet(Base):
    __tablename__ = "salary_sheets"

    id           = Column(Integer, primary_key=True)
    upload_id    = Column(Integer, ForeignKey("document_uploads.id"))
    emp_id       = Column(String(50), index=True)
    emp_name     = Column(String(200))
    gross_salary = Column(Float)
    net_salary   = Column(Float)
    basic_salary = Column(Float)
    deductions   = Column(Float)
    month_year   = Column(String(20))


class PaymentReceipt(Base):
    __tablename__ = "payment_receipts"

    id           = Column(Integer, primary_key=True)
    upload_id    = Column(Integer, ForeignKey("document_uploads.id"))
    challan_no   = Column(String(100))
    amount_paid  = Column(Float)
    payment_date = Column(String(50))
    bank_ref     = Column(String(200))
    month_year   = Column(String(20))


# ─────────────────────────────────────────
# Audit outputs
# ─────────────────────────────────────────

class AuditResult(Base):
    __tablename__ = "audit_results"

    id         = Column(Integer, primary_key=True)
    session_id = Column(String(100), index=True)
    upload_id  = Column(Integer, ForeignKey("document_uploads.id"))
    emp_id     = Column(String(50))
    emp_name   = Column(String(200))
    rule_key   = Column(String(100))
    rule_name  = Column(String(200))
    status     = Column(String(10))    # PASS | FAIL | WARN
    message    = Column(Text)
    details    = Column(JSON)

    upload = relationship("DocumentUpload", back_populates="audit_results")


class AuditReport(Base):
    __tablename__ = "audit_reports"

    id               = Column(Integer, primary_key=True)
    session_id       = Column(String(100), unique=True, index=True)
    company_id       = Column(Integer, ForeignKey("companies.id"))
    total_employees  = Column(Integer)
    pass_count       = Column(Integer)
    fail_count       = Column(Integer)
    warn_count       = Column(Integer)
    summary          = Column(Text)
    full_results     = Column(JSON)
    generated_at     = Column(DateTime, default=datetime.utcnow)
```

---

## 1.3 Base Repository — `app/db/repositories/base.py`

```python
from typing import TypeVar, Generic, Type, Optional
from sqlalchemy.orm import Session
from ..models import Base

ModelType = TypeVar("ModelType", bound=Base)


class BaseRepository(Generic[ModelType]):
    """
    Generic CRUD operations.
    Extend this per entity — never write raw queries in agent nodes.
    """

    def __init__(self, model: Type[ModelType], db: Session):
        self.model = model
        self.db = db

    def get(self, id: int) -> Optional[ModelType]:
        return self.db.query(self.model).filter(self.model.id == id).first()

    def get_all(self) -> list[ModelType]:
        return self.db.query(self.model).all()

    def create(self, obj_data: dict) -> ModelType:
        obj = self.model(**obj_data)
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def bulk_create(self, items: list[dict]) -> None:
        """Efficient batch insert — use this for employee rows."""
        self.db.bulk_insert_mappings(self.model, items)
        self.db.commit()

    def update(self, id: int, data: dict) -> Optional[ModelType]:
        obj = self.get(id)
        if obj:
            for key, val in data.items():
                setattr(obj, key, val)
            self.db.commit()
            self.db.refresh(obj)
        return obj

    def delete(self, id: int) -> bool:
        obj = self.get(id)
        if obj:
            self.db.delete(obj)
            self.db.commit()
            return True
        return False
```

---

## 1.4 Domain Repositories

### `app/db/repositories/company.py`

```python
from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import Company


class CompanyRepository(BaseRepository[Company]):
    def __init__(self, db: Session):
        super().__init__(Company, db)

    def get_by_code(self, code: str) -> Company | None:
        return self.db.query(Company).filter(Company.code == code).first()
```

### `app/db/repositories/upload.py`

```python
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
```

### `app/db/repositories/rules.py`

```python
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
```

### `app/db/repositories/extracted_data.py`

```python
from sqlalchemy.orm import Session
from .base import BaseRepository
from ..models import PFChallan, SalarySheet, PaymentReceipt


class PFChallanRepository(BaseRepository[PFChallan]):
    def __init__(self, db: Session):
        super().__init__(PFChallan, db)

    def get_by_upload(self, upload_id: int) -> list[PFChallan]:
        return (
            self.db.query(PFChallan)
            .filter(PFChallan.upload_id == upload_id)
            .all()
        )


class SalarySheetRepository(BaseRepository[SalarySheet]):
    def __init__(self, db: Session):
        super().__init__(SalarySheet, db)

    def get_by_upload(self, upload_id: int) -> list[SalarySheet]:
        return (
            self.db.query(SalarySheet)
            .filter(SalarySheet.upload_id == upload_id)
            .all()
        )


class PaymentReceiptRepository(BaseRepository[PaymentReceipt]):
    def __init__(self, db: Session):
        super().__init__(PaymentReceipt, db)

    def get_by_upload(self, upload_id: int) -> list[PaymentReceipt]:
        return (
            self.db.query(PaymentReceipt)
            .filter(PaymentReceipt.upload_id == upload_id)
            .all()
        )
```

### `app/db/repositories/reports.py`

```python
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
```

---

## 1.5 Seed Script — `app/db/seed.py`

Run once to populate a demo company and default audit rules.

```python
"""
Run: cd backend && python -m app.db.seed
"""
from .database import SessionLocal, engine
from .models import Base, Company, AuditRule


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    # Check if already seeded
    if db.query(Company).filter(Company.code == "DEMO").first():
        print("Already seeded — skipping")
        db.close()
        return

    company = Company(name="Demo Company Pvt Ltd", code="DEMO")
    db.add(company)
    db.commit()
    db.refresh(company)

    rules = [
        {
            "company_id": company.id,
            "rule_key": "pf_12_percent",
            "rule_name": "Employee PF must equal 12% of basic salary",
            "description": "As per EPF Act — employee contribution = 12% of basic + DA",
            "rule_config": {
                "type": "percentage_check",
                "numerator_field": "employee_pf",
                "denominator_field": "basic_salary",
                "expected_pct": 12.0,
                "tolerance_pct": 0.5,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "emp_in_pf_challan",
            "rule_name": "All salary-sheet employees must appear in PF challan",
            "description": "Cross-doc: every emp_id in salary sheet must exist in PF challan",
            "rule_config": {
                "type": "cross_doc_presence",
                "source": "salary_sheet",
                "target": "pf_challan",
                "match_field": "emp_id",
            },
        },
        {
            "company_id": company.id,
            "rule_key": "payment_within_15_days",
            "rule_name": "Challan payment within 15 days of month end",
            "description": "EPFO rule: payment must be made by 15th of the following month",
            "rule_config": {
                "type": "date_check",
                "payment_date_field": "payment_date",
                "salary_month_field": "month_year",
                "max_days_after_month_end": 15,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "gross_vs_net_check",
            "rule_name": "Net salary must be at least 50% of gross",
            "description": "Sanity check — excessive deductions flag for review",
            "rule_config": {
                "type": "ratio_check",
                "numerator_field": "net_salary",
                "denominator_field": "gross_salary",
                "min_ratio": 0.5,
            },
        },
        {
            "company_id": company.id,
            "rule_key": "pf_total_match",
            "rule_name": "PF challan total matches salary sheet PF deductions sum",
            "description": "Cross-doc: sum of employee_pf in challan == sum of deductions in salary sheet",
            "rule_config": {
                "type": "cross_doc_sum_match",
                "source_doc": "pf_challan",
                "source_field": "employee_pf",
                "target_doc": "salary_sheet",
                "target_field": "deductions",
                "tolerance_pct": 1.0,
            },
        },
    ]

    for rule_data in rules:
        db.add(AuditRule(**rule_data))
    db.commit()

    print(f"Seeded: company.id={company.id}, {len(rules)} rules created")
    db.close()


if __name__ == "__main__":
    seed()
```

```bash
cd backend
python -m app.db.seed
# Output: Seeded: company.id=1, 5 rules created
```

---

## 1.6 Pydantic Schemas — `app/schemas/`

```python
# app/schemas/upload.py
from pydantic import BaseModel
from typing import Optional


class UploadSessionResponse(BaseModel):
    session_id: str
    status: str
    upload_ids: list[int]


class UploadStatusResponse(BaseModel):
    status: str
    current_node: str = ""
    report_id: Optional[int] = None
    errors: list[str] = []
```

```python
# app/schemas/rules.py
from pydantic import BaseModel
from typing import Any, Optional


class RuleResponse(BaseModel):
    id: int
    rule_key: str
    rule_name: str
    description: Optional[str]
    rule_config: Any
    is_active: bool

    class Config:
        from_attributes = True


class RuleUpdateRequest(BaseModel):
    is_active: Optional[bool] = None
    rule_name: Optional[str] = None
    description: Optional[str] = None
    rule_config: Optional[Any] = None
```

```python
# app/schemas/report.py
from pydantic import BaseModel
from typing import Any
from datetime import datetime


class ReportStats(BaseModel):
    total: int
    pass_: int
    fail: int
    warn: int

    class Config:
        populate_by_name = True


class ReportResponse(BaseModel):
    session_id: str
    stats: ReportStats
    summary: str
    results: list[Any]
    generated_at: datetime
```

---

## 1.7 Phase 1 Tests — `tests/test_phase1_db.py`

```python
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, Company, AuditRule, DocumentUpload
from app.db.repositories.company import CompanyRepository
from app.db.repositories.rules import AuditRulesRepository
from app.db.repositories.upload import UploadRepository


@pytest.fixture
def db():
    """In-memory SQLite for tests — no file, no cleanup needed."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def company(db):
    repo = CompanyRepository(db)
    return repo.create({"name": "Test Corp", "code": "TEST"})


# ── Company tests ────────────────────────────────────────────────────

def test_create_company(db):
    repo = CompanyRepository(db)
    c = repo.create({"name": "Acme Ltd", "code": "ACME"})
    assert c.id is not None
    assert c.code == "ACME"


def test_get_company_by_code(db):
    repo = CompanyRepository(db)
    repo.create({"name": "Acme Ltd", "code": "ACME"})
    found = repo.get_by_code("ACME")
    assert found is not None
    assert found.name == "Acme Ltd"


# ── Rules tests ──────────────────────────────────────────────────────

def test_rules_repo_returns_only_active(db, company):
    repo = AuditRulesRepository(db)
    repo.create({
        "company_id": company.id, "rule_key": "r_active",
        "rule_name": "Active Rule", "is_active": True, "rule_config": {},
    })
    repo.create({
        "company_id": company.id, "rule_key": "r_inactive",
        "rule_name": "Inactive Rule", "is_active": False, "rule_config": {},
    })

    active = repo.get_active_for_company(company.id)
    assert len(active) == 1
    assert active[0].rule_key == "r_active"


def test_rules_update_active_flag(db, company):
    repo = AuditRulesRepository(db)
    rule = repo.create({
        "company_id": company.id, "rule_key": "r1",
        "rule_name": "Rule 1", "is_active": True, "rule_config": {},
    })
    repo.update(rule.id, {"is_active": False})
    active = repo.get_active_for_company(company.id)
    assert len(active) == 0


# ── Upload tests ─────────────────────────────────────────────────────

def test_upload_session_grouping(db, company):
    repo = UploadRepository(db)
    repo.create({
        "company_id": company.id, "session_id": "session-abc",
        "original_filename": "salary.xlsx", "file_path": "/tmp/salary.xlsx",
        "doc_type": "salary_sheet", "status": "processing",
    })
    repo.create({
        "company_id": company.id, "session_id": "session-abc",
        "original_filename": "pf.pdf", "file_path": "/tmp/pf.pdf",
        "doc_type": "pf_challan", "status": "processing",
    })
    repo.create({
        "company_id": company.id, "session_id": "session-xyz",
        "original_filename": "other.pdf", "file_path": "/tmp/other.pdf",
        "doc_type": "payment_receipt", "status": "processing",
    })

    session_uploads = repo.get_by_session("session-abc")
    assert len(session_uploads) == 2


def test_upload_status_update(db, company):
    repo = UploadRepository(db)
    upload = repo.create({
        "company_id": company.id, "session_id": "s1",
        "original_filename": "test.pdf", "file_path": "/tmp/test.pdf",
        "doc_type": "pending", "status": "processing",
    })
    repo.set_status(upload.id, "complete")
    refreshed = repo.get(upload.id)
    assert refreshed.status == "complete"


# ── Base repository generic methods ──────────────────────────────────

def test_bulk_create(db, company):
    from app.db.models import SalarySheet
    from app.db.repositories.extracted_data import SalarySheetRepository

    # Need a DocumentUpload first for FK
    upload_repo = UploadRepository(db)
    upload = upload_repo.create({
        "company_id": company.id, "session_id": "s1",
        "original_filename": "salary.xlsx", "file_path": "/tmp/salary.xlsx",
        "doc_type": "salary_sheet", "status": "processing",
    })

    repo = SalarySheetRepository(db)
    rows = [
        {"upload_id": upload.id, "emp_id": "E001", "emp_name": "Alice",
         "gross_salary": 50000.0, "net_salary": 43000.0,
         "basic_salary": 25000.0, "deductions": 7000.0, "month_year": "01-2024"},
        {"upload_id": upload.id, "emp_id": "E002", "emp_name": "Bob",
         "gross_salary": 40000.0, "net_salary": 35000.0,
         "basic_salary": 20000.0, "deductions": 5000.0, "month_year": "01-2024"},
    ]
    repo.bulk_create(rows)

    saved = repo.get_by_upload(upload.id)
    assert len(saved) == 2
    assert saved[0].emp_id == "E001"
```

---

## 1.8 Run Phase 1 Tests

```bash
cd backend
pytest tests/test_phase1_db.py -v

# Expected output:
# test_phase1_db.py::test_create_company PASSED
# test_phase1_db.py::test_get_company_by_code PASSED
# test_phase1_db.py::test_rules_repo_returns_only_active PASSED
# test_phase1_db.py::test_rules_update_active_flag PASSED
# test_phase1_db.py::test_upload_session_grouping PASSED
# test_phase1_db.py::test_upload_status_update PASSED
# test_phase1_db.py::test_bulk_create PASSED
```

---

## ✅ Phase 1 Complete When

- All 7 tests pass
- `python -m app.db.seed` creates company + 5 rules
- `hr_audit.db` file exists with correct tables
- `SELECT * FROM audit_rules;` shows 5 rows

```bash
# Quick DB check
python -c "
from app.db.database import engine
from sqlalchemy import text
with engine.connect() as conn:
    rules = conn.execute(text('SELECT rule_key, is_active FROM audit_rules')).fetchall()
    for r in rules: print(r)
"
```

**→ Move to Phase 2**
