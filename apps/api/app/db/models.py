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
    extracted_data = relationship("DocumentExtractedData", back_populates="upload")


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


class DocumentExtractedData(Base):
    __tablename__ = "document_extracted_data"

    id             = Column(Integer, primary_key=True)
    upload_id      = Column(Integer, ForeignKey("document_uploads.id"), index=True, unique=True)
    session_id     = Column(String(100), index=True)
    doc_type       = Column(String(50), index=True)
    schema_columns = Column(JSON)
    extracted_rows = Column(JSON)
    status         = Column(String(20), default="complete")
    errors         = Column(JSON)
    created_at     = Column(DateTime, default=datetime.utcnow)
    updated_at     = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    upload = relationship("DocumentUpload", back_populates="extracted_data")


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
