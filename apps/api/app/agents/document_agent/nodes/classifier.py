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
- unknown          : Cannot determine the document type"""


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

    try:
        from ....config import settings
        from pydantic import BaseModel, Field
        
        class ClassificationResult(BaseModel):
            doc_type: str = Field(description="The classified document type: pf_challan, salary_sheet, payment_receipt, or unknown")
            confidence: float = Field(description="Confidence score between 0 and 1")
            reasoning: str = Field(description="One sentence reasoning")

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
        
        user_content = [{"type": "text", "text": f"Classify this document:\n\n{preview_text}"}]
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
                raise ValueError("LLM failed to use the structured output tool (returned empty list).")

        doc_type = "unknown"
        if isinstance(result, dict):
            if "args" in result:
                doc_type = result["args"].get("doc_type", "unknown")
            else:
                doc_type = result.get("doc_type", "unknown")
        else:
            doc_type = getattr(result, "doc_type", "unknown")

        return {
            "file_format": file_format,
            "doc_type": doc_type,
            "status": "running",
            "current_node": "classify",
        }

    except Exception as e:
        print(f"Classifier error: {e}")
        return {
            "file_format": file_format,
            "doc_type": "unknown",
            "errors": [f"Classifier LLM call failed: {str(e)}"],
            "status": "failed",
            "current_node": "classify",
        }
