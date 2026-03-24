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
