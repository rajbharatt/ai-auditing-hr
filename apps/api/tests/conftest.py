import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db.models import Base, Company, AuditRule


@pytest.fixture(scope="session")
def in_memory_engine():
    """Shared in-memory DB for the test session."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db(in_memory_engine):
    Session = sessionmaker(bind=in_memory_engine)
    session = Session()
    yield session
    session.rollback()
    session.close()


@pytest.fixture(scope="session")
def seeded_company(in_memory_engine):
    """Create one company + rules used across all tests."""
    Session = sessionmaker(bind=in_memory_engine)
    db = Session()

    company = Company(name="E2E Test Company", code="E2E")
    db.add(company)
    db.commit()
    db.refresh(company)

    rules = [
        AuditRule(
            company_id=company.id,
            rule_key="pf_12_percent",
            rule_name="Employee PF = 12% of basic",
            description="EPF Act compliance",
            rule_config={
                "type": "percentage_check",
                "numerator_field": "employee_pf",
                "denominator_field": "basic_salary",
                "expected_pct": 12.0,
                "tolerance_pct": 0.5,
            },
            is_active=True,
        ),
        AuditRule(
            company_id=company.id,
            rule_key="emp_in_pf_challan",
            rule_name="All salary employees in PF challan",
            description="Cross-doc: emp must exist in PF",
            rule_config={"type": "cross_doc_presence"},
            is_active=True,
        ),
    ]
    for r in rules:
        db.add(r)
    db.commit()
    db.close()

    return company
