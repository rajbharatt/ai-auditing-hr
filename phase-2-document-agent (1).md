# Phase 2 — Document Agent (Classify → Parse → Extract)

> Goal: A standalone sub-graph that takes ONE file and returns structured employee rows.
> Test: Run `pytest tests/test_phase2_doc_agent.py` with real sample files.
> This agent runs 3 times in parallel in Phase 3 — build and test it solo first.

---

## How This Agent Works

```
file_path
    │
    ▼
[classify]  ──── LLM detects: pf_challan | salary_sheet | payment_receipt
    │
    ├── xlsx/csv ──► [parse_pandas]  ──► raw_rows populated (Excel fast-path)
    │
    └── pdf/docx/image ──► [parse_docling]  ──► raw_content populated
                                  │
                                  ▼
                           [extract]  ──── fast-path if raw_rows exist (skip LLM)
                                     └─── LLM path if only raw_content available
                                                │
                                                ▼
                                          rows stored in DB
                                          extracted_rows in state
```

**Fast-path rule**: If `raw_rows` is populated (Excel/CSV via pandas), the extractor skips
the LLM call entirely and writes directly to DB. Saves ~$0.024 per clean spreadsheet.

---

## 2.1 State Definition — `app/agents/state.py`

```python
from typing import TypedDict, Optional, Annotated
from operator import add


class SingleDocState(TypedDict):
    """
    State for one document agent run (classify → parse → extract).
    Used as sub-state when the orchestrator fans out to 3 parallel branches.
    """
    # ── Inputs (set by orchestrator before dispatching) ────────────
    file_path: str
    upload_id: int
    company_id: int

    # ── Classify outputs ───────────────────────────────────────────
    file_format: str    # pdf | xlsx | xls | csv | docx | image
    doc_type: str       # pf_challan | salary_sheet | payment_receipt | unknown

    # ── Parse outputs ──────────────────────────────────────────────
    raw_content: str         # Markdown text from Docling (PDF/DOCX/image path)
    raw_rows: list[dict]     # Pre-parsed rows from pandas (Excel fast-path)

    # ── Extract outputs ────────────────────────────────────────────
    extracted_rows: list[dict]
    schema_columns: list[str]

    # ── Control ────────────────────────────────────────────────────
    errors: Annotated[list[str], add]   # add = append, not overwrite
    status: str             # running | complete | failed
    current_node: str


class HRAuditState(TypedDict):
    """
    Master state for the full multi-agent pipeline.
    Populated by join node after all 3 doc agents complete.
    Used by audit agent and report agent.
    """
    session_id: str
    company_id: int
    file_paths: list[str]
    upload_ids: list[int]

    # Populated after join node
    salary_rows: list[dict]
    pf_rows: list[dict]
    receipt_rows: list[dict]
    doc_upload_ids: dict[str, int]  # {"salary_sheet": 5, "pf_challan": 6, ...}

    # Audit outputs
    audit_rules: list[dict]
    audit_results: list[dict]

    # Report outputs
    report_id: Optional[int]
    report_summary: str

    # Control
    errors: Annotated[list[str], add]
    status: str
    current_node: str
```

---

## 2.2 Classifier Node — `app/agents/document_agent/nodes/classifier.py`

```python
import json
from pathlib import Path
import anthropic
from ....agents.state import SingleDocState

client = anthropic.Anthropic()

# Maps file extension → internal format name used in routing
EXTENSION_FORMAT_MAP = {
    "pdf":  "pdf",
    "docx": "docx",
    "doc":  "docx",
    "xlsx": "xlsx",
    "xls":  "xlsx",
    "csv":  "csv",
    "png":  "image",
    "jpg":  "image",
    "jpeg": "image",
    "tiff": "image",
}

CLASSIFY_SYSTEM_PROMPT = """You are an HR document classifier for Indian companies.

Given a short preview of a document, identify its type from these options:
- pf_challan       : Provident Fund challan — has employee PF contributions, UAN numbers, EPFO details
- salary_sheet     : Monthly salary register — gross/net pay, allowances, deductions per employee
- payment_receipt  : Bank/EPFO payment receipt — challan number, total amount paid, payment date, bank reference
- unknown          : Cannot determine the document type

Respond ONLY with valid JSON. No markdown, no preamble:
{"doc_type": "<type>", "confidence": 0.95, "reasoning": "<one sentence>"}"""


def _get_preview(file_path: str, file_format: str) -> str:
    """Extract a short text preview used for LLM classification."""
    try:
        if file_format in ("xlsx", "xls", "csv"):
            import pandas as pd
            df = pd.read_csv(file_path, nrows=5) if file_format == "csv" \
                 else pd.read_excel(file_path, nrows=5)
            return f"Columns: {list(df.columns)}\n\nSample rows:\n{df.head(3).to_string()}"

        else:
            # PDF, DOCX, image — use Docling for preview
            from docling.document_converter import DocumentConverter
            result = DocumentConverter().convert(file_path)
            text = result.document.export_to_markdown()
            return text[:1500]   # First 1500 chars is enough to classify

    except Exception as e:
        return f"[Preview failed: {str(e)}]"


def classify_node(state: SingleDocState) -> dict:
    file_path = state["file_path"]
    ext = Path(file_path).suffix.lower().lstrip(".")
    file_format = EXTENSION_FORMAT_MAP.get(ext, "unknown")

    if file_format == "unknown":
        return {
            "file_format": "unknown",
            "doc_type": "unknown",
            "errors": [f"Unsupported file extension: .{ext}. "
                       f"Supported: pdf, docx, xlsx, xls, csv, png, jpg, jpeg, tiff"],
            "status": "failed",
            "current_node": "classify",
        }

    preview = _get_preview(file_path, file_format)

    try:
        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=256,
            system=CLASSIFY_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": f"Classify this document:\n\n{preview}",
            }],
        )
        result = json.loads(response.content[0].text)

        return {
            "file_format": file_format,
            "doc_type": result["doc_type"],
            "status": "running",
            "current_node": "classify",
        }

    except json.JSONDecodeError as e:
        return {
            "file_format": file_format,
            "doc_type": "unknown",
            "errors": [f"Classifier JSON parse error: {str(e)}"],
            "status": "failed",
            "current_node": "classify",
        }
    except Exception as e:
        return {
            "file_format": file_format,
            "doc_type": "unknown",
            "errors": [f"Classifier LLM call failed: {str(e)}"],
            "status": "failed",
            "current_node": "classify",
        }
```

---

## 2.3 Parser Node — `app/agents/document_agent/nodes/parser.py`

```python
import json
import pandas as pd
from docling.document_converter import DocumentConverter
from ....agents.state import SingleDocState


def parse_docling_node(state: SingleDocState) -> dict:
    """
    Parse PDFs, DOCX files, and scanned images using Docling.

    Docling handles:
    - Text PDFs  → extracts text and tables directly
    - Scanned PDFs → runs OCR automatically
    - Images (PNG, JPG) → OCR to extract text
    - DOCX → extracts structured content

    Output: raw_content as Markdown string.
    The LLM extractor will parse this Markdown into employee rows.
    """
    try:
        converter = DocumentConverter()
        result = converter.convert(state["file_path"])

        # export_to_markdown preserves tables as | col | col | rows
        # This format is much easier for the LLM to parse than plain text
        raw_content = result.document.export_to_markdown()

        return {
            "raw_content": raw_content,
            "raw_rows": [],     # Empty — LLM extractor handles PDF content
            "current_node": "parse_docling",
        }

    except Exception as e:
        return {
            "raw_content": "",
            "raw_rows": [],
            "errors": [f"Docling parse failed: {str(e)}"],
            "current_node": "parse_docling",
        }


def parse_pandas_node(state: SingleDocState) -> dict:
    """
    Parse Excel (.xlsx, .xls) and CSV files using pandas.

    Key behaviour: populates BOTH raw_content AND raw_rows.
    - raw_rows (list of dicts) → used by extractor fast-path, skips LLM
    - raw_content (markdown table) → fallback if extractor needs LLM for any reason

    Column normalisation:
    - Strips leading/trailing spaces
    - Converts to lowercase
    - Replaces spaces and slashes with underscores
    e.g. "Employee Name" → "employee_name"
         "PF/Month"      → "pf_month"
    """
    try:
        path = state["file_path"]

        if path.endswith(".csv"):
            df = pd.read_csv(path)
        else:
            df = pd.read_excel(path, sheet_name=0)

        # Normalise column names
        df.columns = [
            str(c).strip().lower()
                         .replace(" ", "_")
                         .replace("/", "_")
                         .replace("-", "_")
                         .replace(".", "_")
            for c in df.columns
        ]

        # Drop completely empty rows (common in Excel files with blank rows)
        df = df.dropna(how="all").reset_index(drop=True)

        # Convert to list of dicts — None for NaN values
        raw_rows = json.loads(df.fillna("").to_json(orient="records"))

        return {
            "raw_content": df.to_markdown(index=False),   # Fallback
            "raw_rows": raw_rows,                          # Fast-path data
            "current_node": "parse_pandas",
        }

    except Exception as e:
        return {
            "raw_content": "",
            "raw_rows": [],
            "errors": [f"pandas parse failed: {str(e)}"],
            "current_node": "parse_pandas",
        }
```

---

## 2.4 Extractor Node — `app/agents/document_agent/nodes/extractor.py`

```python
import json
import anthropic
from ....agents.state import SingleDocState
from ....db.database import SessionLocal
from ....db.models import PFChallan, SalarySheet, PaymentReceipt
from ....db.repositories.upload import UploadRepository

client = anthropic.Anthropic()

# Maps doc_type string → SQLAlchemy model for DB write
DOC_TYPE_MODEL_MAP = {
    "pf_challan":      PFChallan,
    "salary_sheet":    SalarySheet,
    "payment_receipt": PaymentReceipt,
}

EXTRACT_SYSTEM_PROMPT = """You are an HR data extraction specialist for Indian payroll documents.

Extract ALL employee records from the document. Return every row, including header context.

Extraction rules:
- One JSON object per employee row
- Normalise all monetary values to plain floats — remove ₹, commas, spaces (e.g. "₹1,500.00" → 1500.0)
- Use snake_case for all field names
- Always include: emp_id, emp_name, month_year
- Infer month_year from document header or context if not a per-row field
- Use null for genuinely missing fields — never invent or estimate values

For PF Challan rows include: emp_id, emp_name, uan_number, basic_salary, employee_pf, employer_pf, month_year
For Salary Sheet rows include: emp_id, emp_name, gross_salary, net_salary, basic_salary, deductions, month_year
For Payment Receipt rows include: challan_no, amount_paid, payment_date, bank_ref, month_year

Respond ONLY with valid JSON. No markdown, no preamble:
{"schema": ["field1", "field2", ...], "rows": [{...}, ...], "month_year": "MM-YYYY"}"""


def _store_rows_to_db(upload_id: int, doc_type: str, rows: list[dict]) -> None:
    """Write extracted rows to the correct table. Updates upload status."""
    model = DOC_TYPE_MODEL_MAP.get(doc_type)
    if not model or not rows:
        return

    db = SessionLocal()
    try:
        # Prefix each row with upload_id foreign key
        records = [{"upload_id": upload_id, **row} for row in rows]
        db.bulk_insert_mappings(model, records)

        # Update upload record with the detected doc_type
        upload_repo = UploadRepository(db)
        upload_repo.update(upload_id, {"doc_type": doc_type, "status": "complete"})

        db.commit()
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()


def extract_node(state: SingleDocState) -> dict:
    upload_id = state["upload_id"]
    doc_type = state["doc_type"]

    # ── Fast-path: Excel/CSV already structured by pandas ─────────────────────
    # raw_rows means pandas already parsed the table — no LLM needed
    if state.get("raw_rows"):
        rows = state["raw_rows"]
        schema = list(rows[0].keys()) if rows else []

        _store_rows_to_db(upload_id, doc_type, rows)

        return {
            "extracted_rows": rows,
            "schema_columns": schema,
            "status": "complete",
            "current_node": "extract",
        }

    # ── LLM path: PDFs, DOCX, scanned images ──────────────────────────────────
    raw_content = state.get("raw_content", "")

    if not raw_content:
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": ["No parseable content found in document"],
            "status": "failed",
            "current_node": "extract",
        }

    # Truncate to 8000 chars — covers most HR documents, stays within context
    content_chunk = raw_content[:8000]

    try:
        response = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=4096,
            system=EXTRACT_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": (
                    f"Document type: {doc_type}\n\n"
                    f"Document content:\n{content_chunk}"
                ),
            }],
        )

        result = json.loads(response.content[0].text)
        rows = result.get("rows", [])
        schema = result.get("schema", [])

        _store_rows_to_db(upload_id, doc_type, rows)

        return {
            "extracted_rows": rows,
            "schema_columns": schema,
            "status": "complete",
            "current_node": "extract",
        }

    except json.JSONDecodeError as e:
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": [f"LLM extraction JSON parse failed: {str(e)}"],
            "status": "failed",
            "current_node": "extract",
        }
    except Exception as e:
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": [f"LLM extraction failed: {str(e)}"],
            "status": "failed",
            "current_node": "extract",
        }
```

---

## 2.5 Document Agent Graph — `app/agents/document_agent/graph.py`

```python
from langgraph.graph import StateGraph, END
from ...agents.state import SingleDocState
from .nodes.classifier import classify_node
from .nodes.parser import parse_docling_node, parse_pandas_node
from .nodes.extractor import extract_node


# ── Routing functions ──────────────────────────────────────────────────────

def route_after_classify(state: SingleDocState) -> str:
    """Branch to the right parser based on file format detected by classifier."""
    if state.get("status") == "failed":
        return END      # Classifier failed — stop here, error is in state

    fmt = state.get("file_format", "unknown")

    if fmt in ("xlsx", "xls", "csv"):
        return "parse_pandas"
    elif fmt in ("pdf", "docx", "image"):
        return "parse_docling"
    else:
        return END      # Unknown format after classify — shouldn't happen but safe


def route_after_parse(state: SingleDocState) -> str:
    """Only proceed to extract if parsing produced some content."""
    has_content = bool(state.get("raw_content") or state.get("raw_rows"))
    if has_content:
        return "extract"
    return END


# ── Graph assembly ─────────────────────────────────────────────────────────

def build_document_agent() -> StateGraph:
    graph = StateGraph(SingleDocState)

    # Register all nodes
    graph.add_node("classify",       classify_node)
    graph.add_node("parse_pandas",   parse_pandas_node)
    graph.add_node("parse_docling",  parse_docling_node)
    graph.add_node("extract",        extract_node)

    # Entry point
    graph.set_entry_point("classify")

    # classify → branch to parser
    graph.add_conditional_edges(
        "classify",
        route_after_classify,
        {
            "parse_pandas":  "parse_pandas",
            "parse_docling": "parse_docling",
            END: END,
        },
    )

    # Both parsers → extract (or end on failure)
    graph.add_conditional_edges(
        "parse_pandas",
        route_after_parse,
        {"extract": "extract", END: END},
    )
    graph.add_conditional_edges(
        "parse_docling",
        route_after_parse,
        {"extract": "extract", END: END},
    )

    # extract always ends
    graph.add_edge("extract", END)

    return graph.compile()


# Singleton — compile once at module import, reuse for all invocations
document_agent = build_document_agent()
```

---

## 2.6 Phase 2 Tests — `tests/test_phase2_doc_agent.py`

Before running: add real sample files to `backend/sample_data/`.

```python
import pytest
from app.agents.document_agent.graph import document_agent


def _base_state(file_path: str, upload_id: int) -> dict:
    return {
        "file_path": file_path,
        "upload_id": upload_id,
        "company_id": 1,
        "file_format": "",
        "doc_type": "",
        "raw_content": "",
        "raw_rows": [],
        "extracted_rows": [],
        "schema_columns": [],
        "errors": [],
        "status": "running",
        "current_node": "",
    }


# ── Test Excel salary sheet (fast-path) ───────────────────────────────────

@pytest.mark.asyncio
async def test_excel_salary_sheet_fast_path():
    """Excel file should skip LLM extraction — raw_rows from pandas."""
    result = await document_agent.ainvoke(
        _base_state("sample_data/salary_sheet_sample.xlsx", upload_id=1)
    )

    assert result["doc_type"] == "salary_sheet", \
        f"Expected salary_sheet, got: {result['doc_type']}"
    assert result["status"] == "complete"
    assert len(result["extracted_rows"]) > 0, "No rows extracted"
    assert "emp_id" in result["schema_columns"] or \
           any("emp" in col for col in result["schema_columns"]), \
        f"Expected emp_id in schema, got: {result['schema_columns']}"
    # Verify fast-path was used (raw_rows should have been populated)
    assert len(result["raw_rows"]) > 0, "raw_rows should be populated for Excel"
    print(f"  Extracted {len(result['extracted_rows'])} salary rows")
    print(f"  Schema: {result['schema_columns']}")


# ── Test PDF PF Challan (LLM extraction path) ─────────────────────────────

@pytest.mark.asyncio
async def test_pdf_pf_challan_llm_path():
    """PDF should go through Docling → LLM extraction."""
    result = await document_agent.ainvoke(
        _base_state("sample_data/pf_challan_sample.pdf", upload_id=2)
    )

    assert result["doc_type"] == "pf_challan", \
        f"Expected pf_challan, got: {result['doc_type']}"
    assert result["status"] == "complete"
    assert len(result["extracted_rows"]) > 0, "No rows extracted from PDF"
    # Verify Docling path was used
    assert result["raw_content"] != "", "raw_content should be populated for PDF"
    print(f"  Extracted {len(result['extracted_rows'])} PF challan rows")


# ── Test payment receipt ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_pdf_payment_receipt():
    result = await document_agent.ainvoke(
        _base_state("sample_data/payment_receipt_sample.pdf", upload_id=3)
    )

    assert result["doc_type"] == "payment_receipt"
    assert result["status"] == "complete"
    print(f"  Receipt rows: {result['extracted_rows']}")


# ── Test error handling ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_unsupported_file_type_fails_gracefully():
    """Unsupported extension should fail with clear error message."""
    result = await document_agent.ainvoke(
        _base_state("sample_data/test.zip", upload_id=99)
    )

    assert result["status"] == "failed"
    assert len(result["errors"]) > 0
    assert "zip" in result["errors"][0].lower() or "unsupported" in result["errors"][0].lower()
    print(f"  Error message: {result['errors'][0]}")


# ── Test data quality ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_extracted_rows_have_required_fields():
    """Every extracted salary row should have emp_id and emp_name."""
    result = await document_agent.ainvoke(
        _base_state("sample_data/salary_sheet_sample.xlsx", upload_id=4)
    )

    assert result["status"] == "complete"
    for row in result["extracted_rows"]:
        assert "emp_id" in row or any(k for k in row if "emp" in k.lower()), \
            f"Row missing emp_id: {row}"


# ── Manual test helper (not pytest) ───────────────────────────────────────

async def run_manual_test():
    """Run this to see full output during development."""
    import json

    print("\n=== Salary Sheet (Excel) ===")
    r = await document_agent.ainvoke(_base_state("sample_data/salary_sheet_sample.xlsx", 1))
    print(f"doc_type: {r['doc_type']}")
    print(f"status: {r['status']}")
    print(f"rows: {len(r['extracted_rows'])}")
    print(f"first row: {json.dumps(r['extracted_rows'][0] if r['extracted_rows'] else {}, indent=2)}")

    print("\n=== PF Challan (PDF) ===")
    r = await document_agent.ainvoke(_base_state("sample_data/pf_challan_sample.pdf", 2))
    print(f"doc_type: {r['doc_type']}")
    print(f"status: {r['status']}")
    print(f"rows: {len(r['extracted_rows'])}")

if __name__ == "__main__":
    import asyncio
    asyncio.run(run_manual_test())
```

---

## 2.7 Run Phase 2 Tests

```bash
cd backend

# Run all Phase 2 tests
pytest tests/test_phase2_doc_agent.py -v -s

# Run single test with output
pytest tests/test_phase2_doc_agent.py::test_excel_salary_sheet_fast_path -v -s

# Manual run with full output
python tests/test_phase2_doc_agent.py
```

---

## 2.8 Troubleshooting

**Docling fails on PDF:**
```bash
pip install docling[pdf]
# Or install poppler: brew install poppler (Mac) / apt install poppler-utils (Linux)
```

**pandas read_excel fails:**
```bash
pip install openpyxl xlrd
```

**LLM returns non-JSON:**
Check the raw response before parsing:
```python
response = client.messages.create(...)
print("RAW:", response.content[0].text)  # Add this temporarily
result = json.loads(response.content[0].text)
```

---

## ✅ Phase 2 Complete When

- Excel salary sheet: extracts rows without LLM call (`raw_rows` populated by pandas)
- PDF PF challan: Docling parses, LLM structures into rows
- Payment receipt: classified and extracted correctly
- Bad file type: fails gracefully with clear error
- Rows appear in `pf_challans`, `salary_sheets`, `payment_receipts` tables after tests

**→ Move to Phase 3**
