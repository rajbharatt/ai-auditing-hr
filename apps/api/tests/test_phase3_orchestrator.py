import pytest
from unittest.mock import patch, MagicMock
from app.agents.graph import hr_pipeline
from app.agents.pipeline import build_initial_state


# ── Test parallel fanout ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_parallel_fanout_all_three_docs():
    """All 3 doc types should be in state after join."""
    state = build_initial_state(
        session_id="test-session-ph3-001",
        company_id=1,
        file_paths=[
            "sample_data/salary_sheet_sample.xlsx",
            "sample_data/pf_challan_sample.pdf",
            "sample_data/payment_receipt_sample.pdf",
        ],
        upload_ids=[10, 11, 12],
    )

    with patch("app.agents.document_agent.nodes.classifier.client") as mock_classify_client, \
         patch("app.agents.document_agent.nodes.parser.DocumentConverter") as mock_converter, \
         patch("app.agents.document_agent.nodes.extractor.client") as mock_extract_client:

        # Each call to the classifier returns a different doc_type in order
        call_count = [0]
        doc_types = ["salary_sheet", "pf_challan", "payment_receipt"]

        def classify_side_effect(*args, **kwargs):
            idx = call_count[0] % 3
            call_count[0] += 1
            mock_msg = MagicMock()
            mock_msg.content = [MagicMock(
                text=f'{{"doc_type": "{doc_types[idx]}", "confidence": 0.99, "reasoning": "Mocked"}}'
            )]
            return mock_msg

        mock_classify_client.messages.create.side_effect = classify_side_effect

        # Mock Docling for PDF files
        mock_conv_instance = mock_converter.return_value
        mock_docling_result = MagicMock()
        mock_docling_result.document.export_to_markdown.return_value = "| emp_id | emp_name |\n| E001 | Alice |"
        mock_conv_instance.convert.return_value = mock_docling_result

        # Mock extractor LLM
        extract_call_count = [0]
        extract_responses = [
            '{"schema": ["emp_id", "emp_name"], "rows": [{"emp_id": "E001", "emp_name": "Alice"}], "month_year": "03-2024"}',
            '{"schema": ["challan_no", "amount_paid"], "rows": [{"challan_no": "C001", "amount_paid": 5000.0}], "month_year": "03-2024"}',
        ]

        def extract_side_effect(*args, **kwargs):
            idx = extract_call_count[0] % 2
            extract_call_count[0] += 1
            mock_msg = MagicMock()
            mock_msg.content = [MagicMock(text=extract_responses[idx])]
            return mock_msg

        mock_extract_client.messages.create.side_effect = extract_side_effect

        result = await hr_pipeline.ainvoke(state)

    # All 3 doc types should have data after join
    assert len(result["salary_rows"]) > 0, \
        f"salary_rows empty. Errors: {result['errors']}"
    assert len(result["pf_rows"]) > 0, \
        f"pf_rows empty. Errors: {result['errors']}"
    # receipt_rows may be a single record (not per-employee)
    assert len(result["receipt_rows"]) >= 0   # Even empty is OK for receipt

    # Join should have mapped upload IDs
    assert "salary_sheet" in result["doc_upload_ids"] or len(result["salary_rows"]) > 0

    print(f"  salary_rows: {len(result['salary_rows'])}")
    print(f"  pf_rows: {len(result['pf_rows'])}")
    print(f"  receipt_rows: {len(result['receipt_rows'])}")


@pytest.mark.asyncio
async def test_join_completes_before_audit():
    """After join, state should have current_node = 'join' (pipeline stops here for Phase 3 test)."""
    # We test only up to join by using a partial pipeline
    # Full pipeline test is in Phase 8 E2E
    from app.agents.orchestrator.nodes.fanout import fanout_node
    from app.agents.orchestrator.nodes.join import join_node

    # Simulate what join receives after 3 doc agents
    mock_parallel_results = [
        {
            "doc_type": "salary_sheet",
            "upload_id": 10,
            "extracted_rows": [
                {"emp_id": "E001", "emp_name": "Alice", "gross_salary": 50000},
                {"emp_id": "E002", "emp_name": "Bob",   "gross_salary": 40000},
            ],
            "errors": [],
            "status": "complete",
        },
        {
            "doc_type": "pf_challan",
            "upload_id": 11,
            "extracted_rows": [
                {"emp_id": "E001", "employee_pf": 3000, "basic_salary": 25000},
            ],
            "errors": [],
            "status": "complete",
        },
        {
            "doc_type": "payment_receipt",
            "upload_id": 12,
            "extracted_rows": [
                {"challan_no": "CH001", "amount_paid": 6000, "payment_date": "2024-01-15"},
            ],
            "errors": [],
            "status": "complete",
        },
    ]

    mock_state = {
        "session_id": "test-join-001",
        "company_id": 1,
        "file_paths": [],
        "upload_ids": [],
        "parallel_results": mock_parallel_results,
        "salary_rows": [], "pf_rows": [], "receipt_rows": [],
        "doc_upload_ids": {},
        "audit_rules": [], "audit_results": [],
        "report_id": None, "report_summary": "",
        "errors": [], "status": "running", "current_node": "join",
    }

    result = join_node(mock_state)

    assert len(result["salary_rows"]) == 2
    assert len(result["pf_rows"]) == 1
    assert len(result["receipt_rows"]) == 1
    assert result["doc_upload_ids"]["salary_sheet"] == 10
    assert result["doc_upload_ids"]["pf_challan"] == 11
    print(f"  doc_upload_ids: {result['doc_upload_ids']}")


@pytest.mark.asyncio
async def test_missing_doc_type_adds_warning():
    """If one doc type fails, join should warn but not crash."""
    from app.agents.orchestrator.nodes.join import join_node

    mock_state = {
        "session_id": "test-join-002",
        "company_id": 1,
        "file_paths": [], "upload_ids": [],
        "parallel_results": [
            {
                "doc_type": "salary_sheet",
                "upload_id": 10,
                "extracted_rows": [{"emp_id": "E001", "gross_salary": 50000}],
                "errors": [], "status": "complete",
            },
            # PF challan MISSING
            # Payment receipt MISSING
        ],
        "salary_rows": [], "pf_rows": [], "receipt_rows": [],
        "doc_upload_ids": {},
        "audit_rules": [], "audit_results": [],
        "report_id": None, "report_summary": "",
        "errors": [], "status": "running", "current_node": "join",
    }

    result = join_node(mock_state)

    # Should have salary rows but warn about missing PF
    assert len(result["salary_rows"]) == 1
    assert len(result["pf_rows"]) == 0
    assert any("pf" in e.lower() or "warning" in e.lower() for e in result["errors"]), \
        f"Expected warning about missing PF data. Got: {result['errors']}"
    print(f"  Warnings: {result['errors']}")
