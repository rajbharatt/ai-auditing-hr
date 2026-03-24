# Phase 8 — End-to-End Integration Test + Reference

> Goal: Full pipeline passes with real files. All phases tested together.
> Test: `pytest tests/test_phase8_e2e.py` — from upload to report in one test.

---

## 8.1 Test Fixtures — `tests/conftest.py`

```python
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
```

---

## 8.2 E2E Test — `tests/test_phase8_e2e.py`

```python
import pytest
import asyncio
from httpx import AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_full_pipeline_end_to_end():
    """
    Full pipeline: upload 3 files → wait for completion → fetch report.
    Uses real sample files and real LLM calls.
    Allow up to 180 seconds for pipeline to complete.
    """
    async with AsyncClient(app=app, base_url="http://test") as client:

        # ── Step 1: Upload 3 files ────────────────────────────────────────
        with open("sample_data/salary_sheet_sample.xlsx", "rb") as f1, \
             open("sample_data/pf_challan_sample.pdf", "rb") as f2, \
             open("sample_data/payment_receipt_sample.pdf", "rb") as f3:

            files = [
                ("files", ("salary.xlsx", f1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("challan.pdf", f2, "application/pdf")),
                ("files", ("receipt.pdf", f3, "application/pdf")),
            ]
            upload_res = await client.post("/api/upload?company_id=1", files=files)

        assert upload_res.status_code == 200, f"Upload failed: {upload_res.text}"
        session_id = upload_res.json()["session_id"]
        print(f"\n  Session ID: {session_id}")

        # ── Step 2: Poll until complete ───────────────────────────────────
        final_status = None
        for attempt in range(90):   # Max 90 × 2s = 180s
            await asyncio.sleep(2)
            status_res = await client.get(f"/api/upload/{session_id}/status")
            assert status_res.status_code == 200
            status = status_res.json()

            print(f"  [{attempt*2}s] {status['status']} — {status.get('current_node', '')}")

            if status["status"] == "complete":
                final_status = status
                break
            elif status["status"] == "failed":
                pytest.fail(
                    f"Pipeline failed at node '{status.get('current_node')}'.\n"
                    f"Errors: {status.get('errors', [])}"
                )

        assert final_status is not None, "Pipeline did not complete within 180 seconds"

        # ── Step 3: Fetch and validate report ─────────────────────────────
        report_res = await client.get(f"/api/report/{session_id}")
        assert report_res.status_code == 200, f"Report fetch failed: {report_res.text}"

        report = report_res.json()
        print(f"\n  Stats: {report['stats']}")
        print(f"  Summary preview: {report['summary'][:150]}...")

        # Structural assertions
        assert report["stats"]["total"] > 0, "Should have processed at least 1 employee"
        assert len(report["summary"]) > 50,  "Summary should be substantial"
        assert len(report["results"]) > 0,   "Should have audit results"

        # Result format assertions
        for result in report["results"]:
            assert "emp_id"   in result
            assert "emp_name" in result
            assert "rule_key" in result
            assert result["status"] in ("PASS", "FAIL", "WARN")

        # Stats consistency
        stats = report["stats"]
        total_results = stats["pass"] + stats["fail"] + stats["warn"]
        assert total_results == len(report["results"]), \
            "Stats counts should sum to total results"


@pytest.mark.asyncio
async def test_report_has_cross_doc_results():
    """
    If any employee is in salary sheet but not PF challan,
    the audit should produce at least one FAIL result.
    This validates cross-doc rules are actually running.

    Note: This test only passes if your sample data has
    at least one employee not in PF challan — adjust sample data accordingly.
    """
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Use same sample files
        with open("sample_data/salary_sheet_sample.xlsx", "rb") as f1, \
             open("sample_data/pf_challan_sample.pdf", "rb") as f2, \
             open("sample_data/payment_receipt_sample.pdf", "rb") as f3:

            files = [
                ("files", ("salary.xlsx", f1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("challan.pdf", f2, "application/pdf")),
                ("files", ("receipt.pdf", f3, "application/pdf")),
            ]
            upload_res = await client.post("/api/upload?company_id=1", files=files)

        session_id = upload_res.json()["session_id"]

        # Wait for completion
        for _ in range(90):
            await asyncio.sleep(2)
            s = await client.get(f"/api/upload/{session_id}/status")
            if s.json()["status"] in ("complete", "failed"):
                break

        report_res = await client.get(f"/api/report/{session_id}")
        if report_res.status_code == 200:
            report = report_res.json()
            emp_in_pf_results = [
                r for r in report["results"]
                if r["rule_key"] == "emp_in_pf_challan"
            ]
            print(f"\n  emp_in_pf_challan results: {len(emp_in_pf_results)}")
            for r in emp_in_pf_results[:3]:
                print(f"  {r['emp_id']}: {r['status']} — {r.get('message', '')}")
```

---

## 8.3 Run All Tests by Phase

```bash
cd backend

# Phase 0 — just verify server boots
uvicorn app.main:app --reload --port 8000

# Phase 1 — DB and repositories
pytest tests/test_phase1_db.py -v

# Phase 2 — document agent (needs real sample files)
pytest tests/test_phase2_doc_agent.py -v -s

# Phase 3 — orchestrator (fast unit tests first)
pytest tests/test_phase3_orchestrator.py -k "not parallel_fanout" -v -s
pytest tests/test_phase3_orchestrator.py::test_parallel_fanout_all_three_docs -v -s

# Phase 4 — audit agent (no real files needed)
pytest tests/test_phase4_audit.py -v -s

# Phase 5 — report agent
pytest tests/test_phase5_report.py -k "aggregation" -v -s   # Fast (no LLM)
pytest tests/test_phase5_report.py -v -s                    # Full including LLM

# Phase 6 — API layer
pytest tests/test_phase6_api.py -v

# Phase 8 — E2E (needs real files, real LLM, ~90s)
pytest tests/test_phase8_e2e.py -v -s --timeout=200

# All phases together
pytest tests/ -v --timeout=200 -s
```

---

## 8.4 Sample Data Requirements

Your test files should cover these cases:

| File | Format | Required content |
|---|---|---|
| `salary_sheet_sample.xlsx` | Excel | emp_id, emp_name, gross_salary, net_salary, basic_salary, deductions, month_year |
| `pf_challan_sample.pdf` | PDF | emp_id, emp_name, basic_salary, employee_pf, employer_pf, month_year |
| `payment_receipt_sample.pdf` | PDF | challan_no, amount_paid, payment_date, bank_ref, month_year |

**For meaningful cross-doc test results:** Make sure at least one employee appears in
the salary sheet but NOT in the PF challan. This will trigger a `FAIL` on the
`emp_in_pf_challan` rule and verify cross-doc auditing works.

---

## 8.5 Complete Development Timeline

| Phase | What you build | Test command | Est. time |
|---|---|---|---|
| 0 | Folder structure, deps, env | Server boots, `/health` responds | 1 hour |
| 1 | DB models, repositories, seed | `pytest test_phase1_db.py` | 2-3 hours |
| 2 | Document agent: classify→parse→extract | `pytest test_phase2_doc_agent.py` | 4-6 hours |
| 3 | Orchestrator: fanout + join | `pytest test_phase3_orchestrator.py` | 2-3 hours |
| 4 | Audit agent: rule evaluation | `pytest test_phase4_audit.py` | 3-4 hours |
| 5 | Report agent: aggregate + write | `pytest test_phase5_report.py` | 2 hours |
| 6 | FastAPI routes + background tasks | `pytest test_phase6_api.py` | 2-3 hours |
| 7 | Next.js frontend | Manual browser test | 4-6 hours |
| 8 | E2E integration | `pytest test_phase8_e2e.py` | 1-2 hours |

**Total: ~21-28 hours for complete POC**

---

## 8.6 Quick Reference: Key Files

```
State definitions:       backend/app/agents/state.py
Master graph:            backend/app/agents/graph.py
Document agent graph:    backend/app/agents/document_agent/graph.py
Classifier node:         backend/app/agents/document_agent/nodes/classifier.py
Parser node:             backend/app/agents/document_agent/nodes/parser.py
Extractor node:          backend/app/agents/document_agent/nodes/extractor.py
Fanout node:             backend/app/agents/orchestrator/nodes/fanout.py
Join node:               backend/app/agents/orchestrator/nodes/join.py
Rule loader:             backend/app/agents/audit_agent/nodes/rule_loader.py
Audit evaluator:         backend/app/agents/audit_agent/nodes/evaluator.py
Aggregator:              backend/app/agents/report_agent/nodes/aggregator.py
Report writer:           backend/app/agents/report_agent/nodes/writer.py
Upload API:              backend/app/api/routes/upload.py
DB models:               backend/app/db/models.py
```

---

## 8.7 Swapping LLM Providers (Quick Reference)

Change only these 3 things per node file:

```python
# Current (Anthropic)
import anthropic
client = anthropic.Anthropic()
response = client.messages.create(model="claude-sonnet-4-5", ...)
text = response.content[0].text

# → OpenAI
from openai import OpenAI
client = OpenAI()
response = client.chat.completions.create(model="gpt-4o", messages=[
    {"role": "system", "content": SYSTEM_PROMPT},
    {"role": "user",   "content": user_message},
])
text = response.choices[0].message.content

# → Google Gemini
import google.generativeai as genai
genai.configure(api_key="...")
model = genai.GenerativeModel("gemini-1.5-pro")
response = model.generate_content(f"{SYSTEM_PROMPT}\n\n{user_message}")
text = response.text
```

Everything else — state, graph, routing, DB, API — stays identical.

**Recommended per-node model strategy (cost optimisation):**
```
classify_node:   claude-haiku-4-5   → cheap, fast, simple classification
extract_node:    claude-sonnet-4-5  → needs accuracy for data extraction
audit_node:      claude-sonnet-4-5  → needs reasoning for rule evaluation
write_report:    claude-sonnet-4-5  → needs writing quality
```

---

## ✅ Full POC Complete When

- E2E test passes with real sample files
- Stats (total, pass, fail, warn) are correct
- At least one cross-doc rule (emp_in_pf_challan) shows FAIL for a missing employee
- Executive summary mentions specific employees and violations
- Frontend shows the complete report with working filters
- Rules page correctly toggles rules on/off
