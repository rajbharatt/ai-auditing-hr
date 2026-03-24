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
