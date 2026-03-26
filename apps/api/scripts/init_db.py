import os
import sys
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy_utils import database_exists, create_database

# Set path to allow importing from the current directory
sys.path.append(os.getcwd())

from app.db.models import Base
from app.db.database import engine

def init_db():
    load_dotenv()
    db_url = os.getenv("DATABASE_URL")
    
    print(f"Target Database URL: {db_url}")
    
    # If using PostgreSQL, we might need to create the database itself first
    # Note: This requires the 'sqlalchemy-utils' package
    try:
        if not database_exists(engine.url):
            print(f"Creating database {engine.url.database}...")
            create_database(engine.url)
        else:
            print(f"Database {engine.url.database} already exists.")
    except Exception as e:
        print(f"Note: Database creation check skipped or failed ({e}). Ensure the DB exists manually if needed.")

    print("Creating tables...")
    try:
        # Import all models to ensure they are registered with Base.metadata
        from app.db.models import Company, AuditRule, DocumentUpload, PFChallan, SalarySheet, PaymentReceipt, DocumentExtractedData, AuditResult, AuditReport
        
        Base.metadata.create_all(bind=engine)
        print("Successfully initialized PostgreSQL database schema.")
        
        # Optional: Seed initial data if needed
        # (e.g., creating a default company)
        # with engine.connect() as conn:
        #     conn.execute(text("INSERT INTO companies (name, code) VALUES ('Demo Company', 'DEMO') ON CONFLICT DO NOTHING;"))
        #     conn.commit()
            
    except Exception as e:
        print(f"Error initializing database schema: {e}")

if __name__ == "__main__":
    # Check for sqlalchemy-utils, install if missing
    try:
        import sqlalchemy_utils
    except ImportError:
        print("Installing sqlalchemy-utils for database management...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "sqlalchemy-utils"])
    
    init_db()
