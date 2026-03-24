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
