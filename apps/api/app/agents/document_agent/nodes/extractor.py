import json
from ....agents.state import SingleDocState
from ....db.database import SessionLocal
from ....db.models import PFChallan, SalarySheet, PaymentReceipt, DocumentExtractedData
from ....db.repositories.upload import UploadRepository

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


DAY_31_FIELDS = [f"day_{idx}" for idx in range(1, 32)]
DAY_30_FIELDS = [f"day_{idx}" for idx in range(1, 31)]

DOC_TYPE_REQUIRED_FIELDS = {
    "payment_receipt": [
        "employer_code_no", "employer_name", "challan_period", "challan_number", "amount_paid",
        "transaction_number", "transaction_status", "challan_created_date", "challan_submitted_date",
        "payment_mode", "bank_name", "branch_name", "ip_address", "portal_url",
        "receipt_generated_datetime", "user_id", "remarks",
    ],
    "pf_challan": [
        "establishment_name", "establishment_id", "wage_month", "total_members",
        "total_epf_contribution_remitted", "total_eps_contribution_remitted",
        "total_epf_eps_contribution_remitted", "lin", "return_month", "contribution_rate_pct",
        "ecr_id", "trrn_number", "salary_disbursement_date", "uploaded_datetime",
        "exemption_status", "remarks", "ecr_type", "total_refund_advance",
        "total_pmrpy_upfront_epf_amount", "total_pmrpy_upfront_eps_amount",
        "total_abry_benefit_amount_ee_share", "total_abry_benefit_amount_er_eps_share",
        "total_abry_benefit_amount_er_epf_share", "abry_total_benefit_amount",
        "pmrpy_total_benefit_amount", "sl_no", "uan", "member_name", "gross_wages",
        "ncp_days", "epf_ee_share", "eps_er_share", "epf_er_pf_share", "edli_contribution",
        "posting_location", "refund_advance", "pmrpy_epf_benefit", "pmrpy_eps_benefit",
        "abry_ee_share_benefit", "abry_er_eps_benefit", "abry_er_epf_benefit", "wages_epf",
        "wages_eps", "wages_edli", "employee_status", "exit_date", "joining_date",
    ],
    "salary_sheet": [
        "sr_no", "code", "pf_no", "uan", "tic", "name", "name_as_per_ot", "skilled", "designation",
        "total", "incentive", "actual_day_s", "total_ot_hours",
        "basic_rate", "hra_rate", "special_allowance_daily_earn_rate", "transport_allowance", "washing_rate", "incentive_rate", "ot_rate",
        "basic_earn", "hra_earn", "special_allowance_daily_earn", "transport_allowance_earn", "washing_earn", "gross_earn", "incentive_earn", "ot_earn",
        "total_gross", "esic_gross_salary", "total_basic", "pf_basic", "pt_wages",
        "pf", "esi", "pt", "canteen_deduction", "advance", "total_deduction", "net_pay",
        "epfo_wages", "epfo", "epfo_diff", "gross", "esic", "esic_diff", "pt_statutory", "pt_diff"
    ],
    "attendance_sheet": [
        "wage_month", "total_working_days", "holiday_dates", "shift", "attendance_type",
        "generated_date", "sr_no", "code", "name", *DAY_31_FIELDS, "present_days",
        "total_days", "actual_paid_days", "half_days", "holiday_count", "incentive_days",
        "absent_days", "leave_days", "week_off_days", "ot_days", "remarks",
    ],
    "ot_sheet": [
        "wage_month", "total_working_days", "shift", "department", "generated_date",
        "sr_no", "code", "name", *DAY_30_FIELDS, "total_ot_hours", "basic_rate",
        "ot_rate", "ot_amount", "ot_days", "remarks",
    ],
}

DOC_TYPE_FIELDS = {
    "pf_challan": DOC_TYPE_REQUIRED_FIELDS["pf_challan"],
    "salary_sheet": DOC_TYPE_REQUIRED_FIELDS["salary_sheet"],
    "payment_receipt": DOC_TYPE_REQUIRED_FIELDS["payment_receipt"],
    "attendance_sheet": DOC_TYPE_REQUIRED_FIELDS["attendance_sheet"],
    "ot_sheet": DOC_TYPE_REQUIRED_FIELDS["ot_sheet"],
}

FIELD_ALIASES = {
    "sr_no": ("sr_no", "sr no", "s_no", "sl_no", "sl no", "serial_no"),
    "code": ("code", "employee_code", "emp_code", "employee_id", "emp_id"),
    "name": ("name", "employee_name", "member_name", "worker_name"),
    "uan": ("uan", "uan_number", "universal_account_number"),
    "member_name": ("member_name", "name_as_per_uan", "employee_name", "name"),
    "challan_number": ("challan_number", "challan_no", "challan", "challan number"),
    "amount_paid": ("amount_paid", "paid_amount", "amount", "amount paid"),
    "transaction_number": ("transaction_number", "transaction_no", "utr", "bank_ref", "transaction number"),
    "employer_code_no": ("employer_code_no", "employer's code no", "employer code no", "employer code"),
    "employer_name": ("employer_name", "employer's name", "employer name"),
    "challan_period": ("challan_period", "challan period", "period"),
    "transaction_status": ("transaction_status", "transaction status", "status"),
    "challan_created_date": ("challan_created_date", "challan created date"),
    "challan_submitted_date": ("challan_submitted_date", "challan submitted date"),
    "total_ot_hours": ("total_ot_hours", "total", "ot_total_hours", "total ot hours"),
    "ot_amount": ("ot_amount", "ot_amt", "ot amount", "ot_amt_"),
    "actual_day_s": ("actual_day_s", "actual days", "effective paid days"),
    "total": ("total", "total days", "total days in period"),
    "incentive": ("incentive", "incentive days"),
    "special_allowance_daily_earn": ("special_allowance_daily_earn", "special allowance ( daily) earn"),
    "special_allowance_daily_earn_rate": ("special_allowance_daily_earn_rate", "special allowance ( daily) earn"),
    "pf_no": ("pf_no", "pf no", "pf number"),
    "skilled": ("skilled", "skill_category"),
    "epfo_diff": ("epfo_diff", "diff"),
    "esic_diff": ("esic_diff", "diff"),
    "pt_diff": ("pt_diff", "diff"),
    "present_days": ("present_days", "present_day"),
    "holiday_count": ("holiday_count", "holi_days", "holiday_days"),
    "wage_month": ("wage_month", "challan_period", "month_year", "salary_month", "month"),
    "establishment_name": ("establishment_name", "name_of_establishment"),
    "establishment_id": ("establishment_id", "establishmentid"),
    "trrn_number": ("trrn_number", "trrn"),
    "ecr_id": ("ecr_id", "ecrid"),
    "wage_month": ("wage_month", "challan_period", "month_year", "salary_month", "month", "wage month"),
    "total_members": ("total_members", "total members", "member count"),
    "total_epf_contribution_remitted": ("total_epf_contribution_remitted", "total epf contribution remitted"),
    "total_eps_contribution_remitted": ("total_eps_contribution_remitted", "total eps contribution remitted"),
    "total_epf_eps_contribution_remitted": ("total_epf_eps_contribution_remitted", "total epf-eps contribution remitted"),
    "gross_wages": ("gross_wages", "gross wages", "gross wage"),
    "epf_ee_share": ("epf_ee_share", "epf ee share", "ee share"),
    "eps_er_share": ("eps_er_share", "eps er share", "er share eps", "pension share"),
    "epf_er_pf_share": ("epf_er_pf_share", "epf er pf share", "er share pf"),
    "edli_contribution": ("edli_contribution", "edli contribution", "edli"),
    "wages_epf": ("wages_epf", "epf wages", "wages epf"),
    "wages_eps": ("wages_eps", "eps wages", "wages eps"),
    "wages_edli": ("wages_edli", "edli wages", "wages edli"),
}

RELEVANT_FIELDS = {
    "pf_challan": ["uan", "member_name", "epf_ee_share", "wages_epf"],
    "salary_sheet": ["code", "name", "net_pay", "total_gross", "total_deduction"],
    "payment_receipt": ["challan_number", "amount_paid", "transaction_number", "employer_code_no"],
    "attendance_sheet": ["code", "name", "present_days", "total_days", "actual_paid_days"],
    "ot_sheet": ["code", "name", "total_ot_hours", "ot_amount"],
}

NUMERIC_FIELDS = {
    "amount_paid", "contribution_rate_pct", "total_members",
    "total_epf_contribution_remitted", "total_eps_contribution_remitted",
    "total_epf_eps_contribution_remitted", "total_refund_advance",
    "total_pmrpy_upfront_epf_amount", "total_pmrpy_upfront_eps_amount",
    "total_abry_benefit_amount_ee_share", "total_abry_benefit_amount_er_eps_share",
    "total_abry_benefit_amount_er_epf_share", "abry_total_benefit_amount",
    "pmrpy_total_benefit_amount", "sl_no", "gross_wages", "ncp_days", "epf_ee_share",
    "eps_er_share", "epf_er_pf_share", "edli_contribution", "refund_advance",
    "pmrpy_epf_benefit", "pmrpy_eps_benefit", "abry_ee_share_benefit",
    "abry_er_eps_benefit", "abry_er_epf_benefit", "wages_epf", "wages_eps",
    "wages_edli", "actual_day_s", "total", "total_ot_hours", "present_days",
    "absent_days", "leave_days", "half_days", "holiday_count", "incentive_days",
    "week_off_days", "basic_rate", "ot_rate", "hra_rate", "special_allowance_daily_earn_rate",
    "transport_allowance", "washing_rate", "incentive_rate",
    "basic_earn", "total_gross", "ot_earn", "gross_earn", "hra_earn", "special_allowance_daily_earn",
    "transport_allowance_earn", "washing_earn", "incentive_earn", "pf_basic",
    "esic_gross_salary", "epfo_wages", "total_basic", "pt_wages",
    "pf", "esi", "pt", "canteen_deduction", "advance", "total_deduction", "net_pay",
    "epfo", "epfo_diff", "gross", "esic", "esic_diff", "pt_statutory", "pt_diff", "ot_days",
}


def _build_extraction_prompt(doc_type: str) -> str:
    required_fields = DOC_TYPE_REQUIRED_FIELDS.get(doc_type, [])
    if not required_fields:
        return EXTRACT_SYSTEM_PROMPT

    fields_list = ", ".join(required_fields)
    return (
        f"{EXTRACT_SYSTEM_PROMPT}\n\n"
        "Schema enforcement:\n"
        f"- This document type is `{doc_type}`.\n"
        f"- Include these fields in every output row: {fields_list}\n"
        "- If a field is not present in source, set it to null.\n"
        "- If document has only summary/document-level values, return a single row with those fields.\n"
        "- Return rows as audit-ready normalized records.\n"
    )


def _is_numeric_field(doc_type: str, field: str) -> bool:
    if field in NUMERIC_FIELDS:
        return True
    if doc_type == "ot_sheet" and field.startswith("day_"):
        return True
    return False


def _aliases_for_field(field: str) -> tuple[str, ...]:
    aliases = list(FIELD_ALIASES.get(field, (field,)))
    if field.startswith("day_"):
        day_number = field.split("_", 1)[1]
        aliases.extend([day_number, f"day {day_number}", f"d{day_number}"])
    return tuple(dict.fromkeys(aliases))


def _normalize_key(value: str) -> str:
    return (
        str(value)
        .strip()
        .lower()
        .replace("&", "and")
        .replace("/", "_")
        .replace("-", "_")
        .replace(".", "_")
        .replace(" ", "_")
    )


def _is_missing_value(value) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    if not text:
        return True
    return text.lower() in {"nan", "none", "null", "na", "n/a"}


def _clean_value(value):
    if _is_missing_value(value):
        return None
    return str(value).strip()


def _to_float(value):
    if _is_missing_value(value):
        return None
    text = str(value).strip()
    text = text.replace(",", "").replace("₹", "").replace("rs.", "").replace("rs", "")
    text = text.replace("%", "").strip()
    if text.startswith("(") and text.endswith(")"):
        text = f"-{text[1:-1]}"
    try:
        return float(text)
    except ValueError:
        return None


def _match_alias_to_field(token: str, doc_type: str) -> str | None:
    token_normalized = _normalize_key(token)
    if token_normalized.isdigit():
        day_number = int(token_normalized)
        if 1 <= day_number <= 31:
            return f"day_{day_number}"

    for field in DOC_TYPE_FIELDS.get(doc_type, []):
        for alias in _aliases_for_field(field):
            alias_normalized = _normalize_key(alias)
            if token_normalized == alias_normalized or alias_normalized in token_normalized:
                return field
    return None


def _normalize_typed_row(raw_row: dict, doc_type: str) -> dict:
    canonical_fields = DOC_TYPE_FIELDS.get(doc_type, [])
    normalized = {field: None for field in canonical_fields}
    normalized_keys = {_normalize_key(k): v for k, v in raw_row.items()}

    for field in canonical_fields:
        match_value = None
        for alias in _aliases_for_field(field):
            alias_key = _normalize_key(alias)
            if alias_key in normalized_keys:
                match_value = normalized_keys[alias_key]
                break
            for key, value in normalized_keys.items():
                if alias_key in key:
                    match_value = value
                    break
            if match_value is not None:
                break

        if _is_numeric_field(doc_type, field):
            normalized[field] = _to_float(match_value)
        else:
            normalized[field] = _clean_value(match_value)

    return normalized


def _find_header_index(raw_rows: list[dict], doc_type: str) -> int:
    best_index = -1
    best_score = 0

    for index, row in enumerate(raw_rows[:25]):
        score = 0
        for value in row.values():
            if _is_missing_value(value):
                continue
            field = _match_alias_to_field(str(value), doc_type)
            if field:
                score += 1
        if score > best_score:
            best_score = score
            best_index = index

    # Require at least two field matches to treat a row as header.
    return best_index if best_score >= 2 else -1


def _normalize_unnamed_rows(raw_rows: list[dict], doc_type: str) -> list[dict]:
    canonical_fields = DOC_TYPE_FIELDS.get(doc_type, [])
    if not canonical_fields:
        return []

    header_index = _find_header_index(raw_rows, doc_type)
    if header_index < 0:
        return []

    header_row = raw_rows[header_index]
    row_keys = list(header_row.keys())
    index_to_field: dict[str, str] = {}

    for key in row_keys:
        field = _match_alias_to_field(header_row.get(key), doc_type)
        if field and field in canonical_fields and field not in index_to_field.values():
            index_to_field[key] = field

    normalized_rows: list[dict] = []
    for data_row in raw_rows[header_index + 1:]:
        normalized = {field: None for field in canonical_fields}
        for key, field in index_to_field.items():
            value = data_row.get(key)
            if _is_numeric_field(doc_type, field):
                normalized[field] = _to_float(value)
            else:
                normalized[field] = _clean_value(value)
        normalized_rows.append(normalized)

    return normalized_rows


def _is_meaningful_row(doc_type: str, row: dict) -> bool:
    fields_to_check = RELEVANT_FIELDS.get(doc_type, [])
    for field in fields_to_check:
        value = row.get(field)
        if isinstance(value, (int, float)):
            return True
        if not _is_missing_value(value):
            return True
    return False


def _normalize_rows(doc_type: str, rows: list[dict]) -> list[dict]:
    if not rows:
        return []

    if doc_type not in DOC_TYPE_FIELDS:
        return rows

    normalized_rows: list[dict]
    sample_keys = {_normalize_key(key) for key in rows[0].keys()}
    has_named_columns = any(not key.startswith("unnamed:_") for key in sample_keys)

    if has_named_columns:
        normalized_rows = [_normalize_typed_row(row, doc_type) for row in rows]
    else:
        normalized_rows = _normalize_unnamed_rows(rows, doc_type)
        if not normalized_rows:
            normalized_rows = [_normalize_typed_row(row, doc_type) for row in rows]

    filtered_rows = [row for row in normalized_rows if _is_meaningful_row(doc_type, row)]
    return filtered_rows


def _extract_json_text(raw_content) -> str:
    if isinstance(raw_content, str):
        return raw_content

    if isinstance(raw_content, list):
        text_parts: list[str] = []
        for chunk in raw_content:
            if isinstance(chunk, str):
                text_parts.append(chunk)
            elif isinstance(chunk, dict):
                if "text" in chunk and isinstance(chunk["text"], str):
                    text_parts.append(chunk["text"])
        return "\n".join(text_parts)

    return str(raw_content)


def _parse_json_payload(text: str) -> dict:
    cleaned = text.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Try to find the first '{' and last '}'
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                pass
        
        # If it's a truncated list of rows, try to repair it
        # Look for "rows": [ ...
        if '"rows":' in cleaned:
            # If it ends with a comma or doesn't have a closing bracket for rows
            rows_start = cleaned.find('"rows":')
            list_start = cleaned.find("[", rows_start)
            if list_start > 0:
                # Try to truncate after the last complete { } block in the list
                last_brace_end = cleaned.rfind("}")
                if last_brace_end > list_start:
                    repaired = cleaned[:last_brace_end + 1] + "]}"
                    try:
                        return json.loads(repaired)
                    except json.JSONDecodeError:
                        pass
        
        raise


def _filter_rows_for_model(model, rows: list[dict]) -> list[dict]:
    allowed_columns = {column.name for column in model.__table__.columns}
    allowed_columns.discard("id")
    allowed_columns.discard("upload_id")
    typed_rows: list[dict] = []
    for row in rows:
        filtered = {key: value for key, value in row.items() if key in allowed_columns}
        if filtered:
            typed_rows.append(filtered)
    return typed_rows


def _upsert_generic_extracted_data(
    db,
    upload_id: int,
    doc_type: str,
    rows: list[dict],
    schema_columns: list[str] | None,
    status: str,
    errors: list[str] | None = None,
) -> None:
    upload_repo = UploadRepository(db)
    upload = upload_repo.get(upload_id)
    session_id = upload.session_id if upload else None
    final_schema = schema_columns or (list(rows[0].keys()) if rows else [])
    final_errors = errors or []

    existing = (
        db.query(DocumentExtractedData)
        .filter(DocumentExtractedData.upload_id == upload_id)
        .first()
    )
    payload = {
        "session_id": session_id,
        "doc_type": doc_type,
        "schema_columns": final_schema,
        "extracted_rows": rows,
        "status": status,
        "errors": final_errors,
    }

    if existing:
        for key, value in payload.items():
            setattr(existing, key, value)
    else:
        db.add(DocumentExtractedData(upload_id=upload_id, **payload))


def _store_rows_to_db(
    upload_id: int,
    doc_type: str,
    rows: list[dict],
    schema_columns: list[str] | None = None,
    status: str = "complete",
    errors: list[str] | None = None,
) -> None:
    """Write extracted rows to type tables + generic extraction snapshot."""
    model = DOC_TYPE_MODEL_MAP.get(doc_type)

    db = SessionLocal()
    try:
        _upsert_generic_extracted_data(
            db=db,
            upload_id=upload_id,
            doc_type=doc_type,
            rows=rows,
            schema_columns=schema_columns,
            status=status,
            errors=errors,
        )

        if model:
            # Prevent duplicates when a document is processed multiple times.
            db.query(model).filter(model.upload_id == upload_id).delete()
            typed_rows = _filter_rows_for_model(model, rows)
            if typed_rows:
                records = [{"upload_id": upload_id, **row} for row in typed_rows]
                db.bulk_insert_mappings(model, records)

        # Update upload record with the detected doc_type
        upload_repo = UploadRepository(db)
        upload_repo.update(upload_id, {"doc_type": doc_type, "status": status})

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
        rows = _normalize_rows(doc_type, state["raw_rows"])
        if not rows:
            rows = state["raw_rows"]
        schema = list(rows[0].keys()) if rows else []

        _store_rows_to_db(upload_id, doc_type, rows, schema_columns=schema, status="complete")

        return {
            "extracted_rows": rows,
            "schema_columns": schema,
            "status": "complete",
            "current_node": "extract",
        }

    # ── LLM path: PDFs, DOCX, scanned images ──────────────────────────────────
    raw_content = state.get("raw_content", "")

    if not raw_content:
        _store_rows_to_db(
            upload_id,
            doc_type,
            [],
            schema_columns=[],
            status="failed",
            errors=["No parseable content found in document"],
        )
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": ["No parseable content found in document"],
            "status": "failed",
            "current_node": "extract",
        }

    # Truncate to 32000 chars — covers most multi-page HR documents
    content_chunk = raw_content[:32000]

    try:
        from ....config import settings

        provider = getattr(settings, "llm_provider", "anthropic")

        if provider == "openai":
            from langchain_openai import ChatOpenAI
            # Use gpt-4o-mini for better speed/cost ratio, but high token limit
            llm = ChatOpenAI(model="gpt-4o-mini", api_key=settings.openai_api_key, temperature=0, max_tokens=16384)
        elif provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI
            llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", google_api_key=settings.gemini_api_key, temperature=0, max_tokens=16384)
        else:
            from langchain_anthropic import ChatAnthropic
            # Claude 3.5 Sonnet has a large context and 8192 max tokens
            llm = ChatAnthropic(model="claude-3-5-sonnet-latest", api_key=settings.anthropic_api_key, temperature=0, max_tokens=8192)

        response = llm.invoke([
            ("system", _build_extraction_prompt(doc_type)),
            ("user", f"Document type: {doc_type}\n\nDocument content:\n{content_chunk}"),
        ])

        payload = _parse_json_payload(_extract_json_text(getattr(response, "content", response)))
        raw_rows = payload.get("rows", [])
        raw_schema = payload.get("columns", payload.get("schema_columns", payload.get("schema", [])))

        rows = _normalize_rows(doc_type, raw_rows)
        schema = raw_schema or (list(rows[0].keys()) if rows else [])

        _store_rows_to_db(upload_id, doc_type, rows, schema_columns=schema, status="complete")

        return {
            "extracted_rows": rows,
            "schema_columns": schema,
            "status": "complete",
            "current_node": "extract",
        }

    except json.JSONDecodeError as e:
        error_message = f"LLM extraction JSON parse failed: {str(e)}"
        _store_rows_to_db(
            upload_id,
            doc_type,
            [],
            schema_columns=[],
            status="failed",
            errors=[error_message],
        )
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": [error_message],
            "status": "failed",
            "current_node": "extract",
        }
    except Exception as e:
        error_message = f"LLM extraction failed: {str(e)}"
        _store_rows_to_db(
            upload_id,
            doc_type,
            [],
            schema_columns=[],
            status="failed",
            errors=[error_message],
        )
        return {
            "extracted_rows": [],
            "schema_columns": [],
            "errors": [error_message],
            "status": "failed",
            "current_node": "extract",
        }
