import pytest
from unittest.mock import patch, MagicMock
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
    with patch("app.agents.document_agent.nodes.classifier.client") as mock_classify_client:
        # Mock classifier response
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text='{"doc_type": "salary_sheet", "confidence": 0.99, "reasoning": "Mocked"}')]
        mock_classify_client.messages.create.return_value = mock_msg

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
    with patch("app.agents.document_agent.nodes.classifier.client") as mock_classify_client, \
         patch("app.agents.document_agent.nodes.parser.DocumentConverter") as mock_converter, \
         patch("app.agents.document_agent.nodes.extractor.client") as mock_extract_client:
        
        # Mock classifier
        mock_msg_c = MagicMock()
        mock_msg_c.content = [MagicMock(text='{"doc_type": "pf_challan", "confidence": 0.99, "reasoning": "Mocked"}')]
        mock_classify_client.messages.create.return_value = mock_msg_c

        # Mock Docling
        mock_conv_instance = mock_converter.return_value
        mock_result = MagicMock()
        mock_result.document.export_to_markdown.return_value = "| emp_id | emp_name |\n| E001 | Alice |"
        mock_conv_instance.convert.return_value = mock_result

        # Mock extractor
        mock_msg_e = MagicMock()
        mock_msg_e.content = [MagicMock(text='{"schema": ["emp_id", "emp_name"], "rows": [{"emp_id": "E001", "emp_name": "Alice"}], "month_year": "01-2024"}')]
        mock_extract_client.messages.create.return_value = mock_msg_e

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
    with patch("app.agents.document_agent.nodes.classifier.client") as mock_classify_client, \
         patch("app.agents.document_agent.nodes.parser.DocumentConverter") as mock_converter, \
         patch("app.agents.document_agent.nodes.extractor.client") as mock_extract_client:
        
        # Mock classifier
        mock_msg_c = MagicMock()
        mock_msg_c.content = [MagicMock(text='{"doc_type": "payment_receipt", "confidence": 0.99, "reasoning": "Mocked"}')]
        mock_classify_client.messages.create.return_value = mock_msg_c

        # Mock Docling
        mock_conv_instance = mock_converter.return_value
        mock_result = MagicMock()
        mock_result.document.export_to_markdown.return_value = "Receipt details..."
        mock_conv_instance.convert.return_value = mock_result

        # Mock extractor
        mock_msg_e = MagicMock()
        mock_msg_e.content = [MagicMock(text='{"schema": ["challan_no", "amount_paid"], "rows": [{"challan_no": "C123", "amount_paid": 5000.0}], "month_year": "01-2024"}')]
        mock_extract_client.messages.create.return_value = mock_msg_e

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
    with patch("app.agents.document_agent.nodes.classifier.client") as mock_classify_client:
        # Mock classifier
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text='{"doc_type": "salary_sheet", "confidence": 0.99, "reasoning": "Mocked"}')]
        mock_classify_client.messages.create.return_value = mock_msg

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
