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

CLASSIFY_SYSTEM_PROMPT = """You are a precise HR document classifier for Indian manufacturing/contractor companies.

Given a short preview of a document (text snippet, column headers, or visible field names),
identify its type by matching it against the 5 known document profiles below.
Return ONLY the matching label — no explanation unless asked.

---

## DOCUMENT PROFILES

---

### 1. esic_payment_receipt
**What it is:** Online payment confirmation from the ESIC portal after depositing
employee health insurance contributions.

**Definitive identifiers (any 2 = match):**
- Text contains "ESIC" or "Employees' State Insurance Corporation"
- Field "Employer's Code No" present (format: 18-digit numeric, e.g. 18000251950000999)
- Field "Challan Number" with format like 01824145144479
- Field "Amount Paid" showing a lump-sum rupee figure (no per-employee breakdown)
- Field "Transaction Number" (bank reference)
- Field "Challan Period" showing a month (e.g. Nov-2024)
- Status line like "Transaction status: Completed Successfully"
- Source URL contains esic.in

**What it is NOT:** Does NOT contain per-employee rows, UAN numbers, or wage breakdowns.

---

### 2. epfo_challan
**What it is:** Employee Provident Fund Electronic Challan Cum Return (ECR) — the
monthly PF remittance document filed with EPFO showing contributions for each member.

**Definitive identifiers (any 2 = match):**
- Header text: "EMPLOYEE'S PROVIDENT FUND" and/or "ELECTRONIC CHALLAN CUM RETURN (ECR)"
- Field "Establishment Id" (format: state code + alphanumeric, e.g. MPIND1543402000)
- Field "TRRN Number" (Transaction Reference Number for EPFO)
- Field "ECR Id" (numeric ECR identifier)
- Field "Total Members" (total employee count)
- Fields "Total EPF Contribution Remitted" and "Total EPS Contribution Remitted"
- Per-employee rows with columns: UAN, NCP Days, EPF EE Share, EPS ER Share, EDLI
- Acronyms PMRPY, ABRY, ECR Type present

**What it is NOT:** Does NOT show full salary breakdowns, allowances, or deductions
beyond EPF/EPS amounts.

---

### 3. salary_sheet_register
**What it is:** The master monthly wages register (Register of Wages under Contract
Labour Act) showing full pay computation for every employee — rates, earnings,
deductions, and net pay.

**Definitive identifiers (any 2 = match):**
- Title text: "REGISTER OF WAGES" or "WAGES SHEET [MONTH'YY]"
- Column header row containing ALL or most of: Sr No, Code, PF NO, UAN, TIC, Name,
  Designation, Skilled/Semi Skilled/Highly Skilled category
- Earnings rate columns: "Basic rate", "HRA Rate", "OT rate", "Incentive rate",
  "Washing Rate", "Special Allowance"
- Earnings amount columns: "Basic Earn", "HRA EARN", "Gross Earn", "OT Earn",
  "Total Gross"
- Deduction columns: "PF", "ESI" or "ESIC", "PT" (Professional Tax), "Canteen
  Deduction", "Advance", "Total Deduction"
- Net pay column: "Net Pay" or "Net Salary"
- Compliance check columns at end: "EPFO Wages", "ESIC Gross Salary", "PT Wages"
  (used for statutory cross-verification)

**What it is NOT:** Does NOT show daily attendance codes (P/A/HO) or hourly OT logs.

---

### 4. attendance_sheet
**What it is:** Daily attendance register showing each employee's presence/absence
for every calendar day of the month.

**Definitive identifiers (any 2 = match):**
- Columns: Sr No, Code/Employee ID, Name — followed by day numbers 1 through 28/30/31
- Cell values in day columns are TEXT codes, specifically: P (Present), A (Absent),
  HO or H (Holiday), WO or W (Week Off), CL (Casual Leave), ML (Medical Leave),
  EL (Earned Leave), HD (Half Day)
- Summary columns at end: "Present Days", "Total Days", "Actual Paid Days",
  "Incentive Days", "Half Days"
- NO rupee amounts, NO wage/salary figures in the body rows
- Typically an .xls or .xlsx file with 33–45 columns

**What it is NOT:** Does NOT contain numeric hour values in the day columns (those
are in OT Sheet), and does NOT contain salary computations.

---

### 5. ot_sheet
**What it is:** Overtime register showing the number of OT hours worked by each
employee for each day of the month, along with per-employee OT amount.

**Definitive identifiers (any 2 = match):**
- Columns: Sr No, Code/Employee ID, Name — followed by day numbers 1 through 28/30/31
- Cell values in day columns are NUMERIC ONLY — representing hours worked in OT
  (typically 0, 2, 3, 4, 8). Never text codes like P/A/HO.
- Summary columns at end: "TOTAL" (total OT hours for the month), "Basic Rate",
  "OT Rate", "OT Amt." or "OT Amount"
- Document title or filename contains "OT" or "Over Time" or "Overtime"
- NO text attendance codes (P/A/HO) anywhere in day columns

**What it is NOT:** Does NOT contain P/A/HO codes (those are in Attendance Sheet),
and does NOT contain full salary deduction columns.

---

## DISAMBIGUATION RULES
(Apply when two profiles seem to match)

| Ambiguous pair                      | Deciding signal                                               |
|-------------------------------------|---------------------------------------------------------------|
| attendance_sheet vs ot_sheet        | Day-column values: TEXT codes (P/A/HO) → attendance_sheet;   |
|                                     | NUMERIC values (0/4/8 hours) → ot_sheet                      |
| esic_payment_receipt vs epfo_challan| esic has "ESIC"/"Employer's Code No" and NO per-employee rows;|
|                                     | epfo has "ECR"/"TRRN"/"Establishment Id" WITH per-member rows |
| salary_sheet_register vs ot_sheet   | salary has "Net Pay" + full deduction columns; ot has only    |
|                                     | "OT Amt." and no PF/ESI/PT deduction columns                  |
| salary_sheet_register vs epfo_challan| salary has HRA, Gross, Net Pay; epfo has only EPF/EPS/EDLI   |

---

## OUTPUT FORMAT

Return exactly one of these labels:
- esic_payment_receipt
- epfo_challan
- salary_sheet_register
- attendance_sheet
- ot_sheet
- unknown

If fewer than 2 definitive identifiers match any profile, return: unknown"""

DOC_TYPE_NORMALIZATION_MAP = {
    "esic_payment_receipt": "payment_receipt",
    "payment_receipt": "payment_receipt",
    "epfo_challan": "pf_challan",
    "pf_challan": "pf_challan",
    "salary_sheet_register": "salary_sheet",
    "salary_sheet": "salary_sheet",
    "attendance_sheet": "attendance_sheet",
    "ot_sheet": "ot_sheet",
    "unknown": "unknown",
}


def _normalize_llm_label(label: str) -> str:
    cleaned = str(label).strip().lower().replace("-", "_").replace(" ", "_")
    return DOC_TYPE_NORMALIZATION_MAP.get(cleaned, "unknown")


def _keyword_hit(text: str, keywords: tuple[str, ...]) -> bool:
    return any(keyword in text for keyword in keywords)


def _heuristic_doc_type(file_path: str, preview_text: str) -> str:
    filename = Path(file_path).name.lower()
    text = f"{filename}\n{preview_text.lower()}"

    if _keyword_hit(text, ("epfo", "electronic_challan_cum_return", "electronic challan cum return", "trrn", "ecr id", "establishment id", "employee's provident fund")):
        return "pf_challan"

    if _keyword_hit(text, ("register of wages", "wages sheet", "salary sheet", "net pay", "gross earn", "total deduction", "hra rate")):
        return "salary_sheet"

    if _keyword_hit(text, ("esic", "employees' state insurance corporation", "employer's code no", "transaction status", "challan period")):
        return "payment_receipt"

    if _keyword_hit(text, ("attendance", "present days", "actual paid days", "half days", "p/a/ho")):
        return "attendance_sheet"

    if _keyword_hit(text, ("ot sheet", "overtime", "over time", "ot amt", "ot amount", "total ot")):
        return "ot_sheet"

    return "unknown"


def _get_preview(file_path: str, file_format: str) -> tuple[str, str | None]:
    """Extract a short text preview and optionally a base64 image used for LLM classification."""
    try:
        if file_format in ("xlsx", "xls", "csv"):
            import pandas as pd
            df = pd.read_csv(file_path, nrows=5) if file_format == "csv" \
                 else pd.read_excel(file_path, nrows=5)
            return f"Columns: {list(df.columns)}\n\nSample rows:\n{df.head(3).to_string()}", None

        elif file_format == "pdf":
            import fitz
            import base64
            doc = fitz.open(file_path)
            text = ""
            for page in doc[:2]:
                text += page.get_text() + "\n"
            
            # If the extracted text is very sparse, it's likely a scanned/OCR document.
            # Render the first page as an image and pass it to the Vision LLM!
            img_b64 = None
            if len(text.strip()) < 100:
                pix = doc[0].get_pixmap(dpi=150)
                img_b64 = base64.b64encode(pix.tobytes("png")).decode("utf-8")
                
            return text[:1500], img_b64
            
        elif file_format in ("docx", "doc"):
            import docx2txt
            text = docx2txt.process(file_path)
            return text[:1500], None
        else:
            return f"[Unsupported format for preview: {file_format}]", None

    except Exception as e:
        print(f"Docling/Pandas preview failed for {file_path}: {e}")
        return f"[Preview failed: {str(e)}]", None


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

    preview_text, preview_image = _get_preview(file_path, file_format)
    print(f"Preview content for {file_path}: {preview_text}", flush=True)
    heuristic_doc_type = _heuristic_doc_type(file_path, preview_text)

    try:
        from ....config import settings
        from pydantic import BaseModel, Field
        
        class ClassificationResult(BaseModel):
            doc_type: str = Field(description="Return exactly one label: esic_payment_receipt, epfo_challan, salary_sheet_register, attendance_sheet, ot_sheet, or unknown.")

        provider = getattr(settings, "llm_provider", "anthropic")
        
        if provider == "openai":
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(model="gpt-4o-mini", api_key=settings.openai_api_key, temperature=0)
            
        elif provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI
            llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", google_api_key=settings.gemini_api_key, temperature=0)
            
        else:
            from langchain_anthropic import ChatAnthropic
            llm = ChatAnthropic(model="claude-3-5-sonnet-latest", api_key=settings.anthropic_api_key, temperature=0, max_tokens=256)

        structured_llm = llm.with_structured_output(ClassificationResult)
        
        user_content = [{
            "type": "text",
            "text": (
                f"Filename: {Path(file_path).name}\n"
                f"File format: {file_format}\n\n"
                f"Classify this document:\n\n{preview_text}"
            ),
        }]
        if preview_image:
            print("Native OCR text missing. Passing Base64 image layout to Vision LLM...", flush=True)
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{preview_image}"}
            })

        result = structured_llm.invoke([
            ("system", CLASSIFY_SYSTEM_PROMPT),
            ("user", user_content)
        ])

        print(f"Raw LLM Classification Result: {result}", flush=True)

        # Some LangChain wrappers might return a list of parsed tool objects
        if isinstance(result, list):
            if len(result) > 0:
                result = result[0]
            else:
                print("LLM returned empty structured output list; falling back to heuristic classification.", flush=True)
                result = {"doc_type": "unknown"}

        doc_type = "unknown"
        if isinstance(result, dict):
            if "args" in result:
                doc_type = result["args"].get("doc_type", "unknown")
            else:
                doc_type = result.get("doc_type", "unknown")
        else:
            doc_type = getattr(result, "doc_type", "unknown")

        doc_type = _normalize_llm_label(doc_type)
        if doc_type == "unknown" and heuristic_doc_type != "unknown":
            doc_type = heuristic_doc_type

        return {
            "file_format": file_format,
            "doc_type": doc_type,
            "status": "running",
            "current_node": "classify",
        }

    except Exception as e:
        print(f"Classifier error: {e}")
        if heuristic_doc_type != "unknown":
            return {
                "file_format": file_format,
                "doc_type": heuristic_doc_type,
                "status": "running",
                "current_node": "classify",
            }
        return {
            "file_format": file_format,
            "doc_type": "unknown",
            "errors": [f"Classifier LLM call failed: {str(e)}"],
            "status": "failed",
            "current_node": "classify",
        }
