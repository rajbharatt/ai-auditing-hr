import os
import sqlite3
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

# Set path to allow importing from the current directory
sys.path.append(os.getcwd())

# Import models from our app
from app.db.models import Base, Company, AuditRule, DocumentUpload, PFChallan, SalarySheet, PaymentReceipt, DocumentExtractedData, AuditResult, AuditReport

# Load env to get DATABASE_URL
load_dotenv()
POSTGRES_URL = os.getenv("DATABASE_URL")
SQLITE_PATH = "hr_audit.db"

def migrate():
    if not os.path.exists(SQLITE_PATH):
        print(f"SQLite DB not found at {SQLITE_PATH}")
        return
        
    sqlite_conn = sqlite3.connect(SQLITE_PATH)
    sqlite_conn.row_factory = sqlite3.Row
    sqlite_cursor = sqlite_conn.cursor()
    
    pg_engine = create_engine(POSTGRES_URL)
    PgSession = sessionmaker(bind=pg_engine)
    pg_session = PgSession()

    print(f"Starting migration from SQLite ({SQLITE_PATH}) to Postgres ({POSTGRES_URL})")

    # Tables in migration order (due to FKs)
    # Companies
    # AuditRules
    # DocumentUploads
    # Extracted data per file
    
    tables = [
        ("companies", Company),
        ("audit_rules", AuditRule),
        ("document_uploads", DocumentUpload),
        ("pf_challans", PFChallan),
        ("salary_sheets", SalarySheet),
        ("payment_receipts", PaymentReceipt),
        ("document_extracted_data", DocumentExtractedData),
        ("audit_results", AuditResult),
        ("audit_reports", AuditReport),
    ]

    for table_name, Model in tables:
        print(f"Migrating table: {table_name}")
        sqlite_cursor.execute(f"SELECT * FROM {table_name}")
        rows = sqlite_cursor.fetchall()
        
        for row in rows:
            data = dict(row)
            # Filter out keys not in the Postgres model
            valid_keys = {column.name for column in Model.__table__.columns}
            filtered_data = {k: v for k, v in data.items() if k in valid_keys}
            
            # Use merge to insert or update existing records based on ID
            # This handles case where some data already exists
            obj = Model(**filtered_data)
            pg_session.merge(obj)
            
        pg_session.commit()
        print(f"  Finished {table_name}: {len(rows)} rows.")

    pg_session.close()
    sqlite_conn.close()
    print("Migration complete!")

if __name__ == "__main__":
    migrate()
