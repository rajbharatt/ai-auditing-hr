# Phase 0 — Project Setup & Folder Structure

> Goal: Runnable skeleton with correct folder structure, dependencies installed, server boots.
> Test: `uvicorn app.main:app --reload` starts with no errors. `/docs` loads.

---

## 0.1 Full Folder Structure

Create every folder and `__init__.py` first. This prevents circular import issues later.

```
hr-audit-system/
│
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── config.py
│   │   │
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── dependencies.py
│   │   │   └── routes/
│   │   │       ├── __init__.py
│   │   │       ├── upload.py
│   │   │       ├── rules.py
│   │   │       └── reports.py
│   │   │
│   │   ├── agents/
│   │   │   ├── __init__.py
│   │   │   ├── state.py
│   │   │   ├── graph.py
│   │   │   │
│   │   │   ├── document_agent/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── graph.py
│   │   │   │   └── nodes/
│   │   │   │       ├── __init__.py
│   │   │   │       ├── classifier.py
│   │   │   │       ├── parser.py
│   │   │   │       └── extractor.py
│   │   │   │
│   │   │   ├── orchestrator/
│   │   │   │   ├── __init__.py
│   │   │   │   └── nodes/
│   │   │   │       ├── __init__.py
│   │   │   │       ├── fanout.py
│   │   │   │       └── join.py
│   │   │   │
│   │   │   ├── audit_agent/
│   │   │   │   ├── __init__.py
│   │   │   │   └── nodes/
│   │   │   │       ├── __init__.py
│   │   │   │       ├── rule_loader.py
│   │   │   │       └── evaluator.py
│   │   │   │
│   │   │   └── report_agent/
│   │   │       ├── __init__.py
│   │   │       └── nodes/
│   │   │           ├── __init__.py
│   │   │           ├── aggregator.py
│   │   │           └── writer.py
│   │   │
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   ├── database.py
│   │   │   ├── models.py
│   │   │   └── repositories/
│   │   │       ├── __init__.py
│   │   │       ├── base.py
│   │   │       ├── company.py
│   │   │       ├── upload.py
│   │   │       ├── rules.py
│   │   │       ├── extracted_data.py
│   │   │       └── reports.py
│   │   │
│   │   └── schemas/
│   │       ├── __init__.py
│   │       ├── upload.py
│   │       ├── rules.py
│   │       └── report.py
│   │
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_phase1_db.py
│   │   ├── test_phase2_doc_agent.py
│   │   ├── test_phase3_orchestrator.py
│   │   ├── test_phase4_audit.py
│   │   ├── test_phase5_report.py
│   │   ├── test_phase6_api.py
│   │   └── test_phase8_e2e.py
│   │
│   ├── sample_data/
│   │   ├── salary_sheet_sample.xlsx
│   │   ├── pf_challan_sample.pdf
│   │   └── payment_receipt_sample.pdf
│   │
│   ├── uploads/                  ← auto-created at runtime
│   ├── .env
│   ├── .env.example
│   └── requirements.txt
│
└── frontend/
    ├── app/
    │   ├── layout.tsx
    │   ├── page.tsx
    │   ├── upload/
    │   │   └── page.tsx
    │   ├── rules/
    │   │   └── page.tsx
    │   └── reports/
    │       └── [sessionId]/
    │           └── page.tsx
    ├── components/
    │   ├── upload/
    │   │   ├── FileDropzone.tsx
    │   │   ├── UploadProgress.tsx
    │   │   └── CompanySelector.tsx
    │   ├── rules/
    │   │   ├── RulesTable.tsx
    │   │   └── RuleEditor.tsx
    │   └── report/
    │       ├── SummaryCard.tsx
    │       ├── EmployeeResultsTable.tsx
    │       └── StatusBadge.tsx
    ├── lib/
    │   ├── api.ts
    │   └── types.ts
    ├── .env.local
    └── package.json
```

---

## 0.2 Create All Folders at Once

```bash
# From project root
mkdir -p backend/app/api/routes
mkdir -p backend/app/agents/document_agent/nodes
mkdir -p backend/app/agents/orchestrator/nodes
mkdir -p backend/app/agents/audit_agent/nodes
mkdir -p backend/app/agents/report_agent/nodes
mkdir -p backend/app/db/repositories
mkdir -p backend/app/schemas
mkdir -p backend/tests
mkdir -p backend/sample_data
mkdir -p backend/uploads

# Create all __init__.py files
touch backend/app/__init__.py
touch backend/app/api/__init__.py
touch backend/app/api/routes/__init__.py
touch backend/app/agents/__init__.py
touch backend/app/agents/document_agent/__init__.py
touch backend/app/agents/document_agent/nodes/__init__.py
touch backend/app/agents/orchestrator/__init__.py
touch backend/app/agents/orchestrator/nodes/__init__.py
touch backend/app/agents/audit_agent/__init__.py
touch backend/app/agents/audit_agent/nodes/__init__.py
touch backend/app/agents/report_agent/__init__.py
touch backend/app/agents/report_agent/nodes/__init__.py
touch backend/app/db/__init__.py
touch backend/app/db/repositories/__init__.py
touch backend/app/schemas/__init__.py
touch backend/tests/__init__.py
```

---

## 0.3 Requirements

```txt
# backend/requirements.txt

# Web framework
fastapi==0.111.0
uvicorn[standard]==0.30.0
python-multipart==0.0.9
aiofiles==23.2.1

# LangGraph + LangChain
langgraph==0.1.19
langchain==0.2.6
langchain-anthropic==0.1.15

# Anthropic SDK (direct)
anthropic==0.28.0

# Document parsing
docling==1.16.0
pandas==2.2.2
openpyxl==3.1.4

# Database
sqlalchemy==2.0.30

# Settings
python-dotenv==1.0.1
pydantic==2.7.3
pydantic-settings==2.3.0

# Testing
pytest==8.2.2
pytest-asyncio==0.23.7
httpx==0.27.0
```

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

---

## 0.4 Environment Variables

```bash
# backend/.env
ANTHROPIC_API_KEY=sk-ant-your-key-here
DATABASE_URL=sqlite:///./hr_audit.db
UPLOAD_DIR=./uploads
ENVIRONMENT=development
```

```bash
# backend/.env.example  (commit this, not .env)
ANTHROPIC_API_KEY=your-key-here
DATABASE_URL=sqlite:///./hr_audit.db
UPLOAD_DIR=./uploads
ENVIRONMENT=development
```

---

## 0.5 Config — `app/config.py`

```python
from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    anthropic_api_key: str
    database_url: str = "sqlite:///./hr_audit.db"
    upload_dir: str = "./uploads"
    environment: str = "development"

    class Config:
        env_file = ".env"


settings = Settings()

# Ensure upload dir exists at import time
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
```

---

## 0.6 Minimal Boot App — `app/main.py`

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="HR Audit System", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "version": "1.0.0"}
```

---

## 0.7 Frontend Bootstrap

```bash
cd frontend
npx create-next-app@latest . --typescript --tailwind --app --no-src-dir
npm install
```

```bash
# frontend/.env.local
NEXT_PUBLIC_API_URL=http://localhost:8000
```

---

## 0.8 Phase 0 Test

```bash
# Terminal 1 — backend
cd backend
uvicorn app.main:app --reload --port 8000

# Verify
curl http://localhost:8000/health
# Expected: {"status":"ok","version":"1.0.0"}

# Open API docs
open http://localhost:8000/docs
```

```bash
# Terminal 2 — frontend
cd frontend
npm run dev

# Open
open http://localhost:3000
```

---

## ✅ Phase 0 Complete When

- `uvicorn app.main:app --reload` starts with zero import errors
- `GET /health` returns `{"status": "ok"}`
- `/docs` loads the Swagger UI
- `npm run dev` starts Next.js on port 3000
- All folders and `__init__.py` files exist

**→ Move to Phase 1**
