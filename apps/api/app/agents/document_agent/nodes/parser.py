import json
from pathlib import Path
import pandas as pd
from docling.document_converter import DocumentConverter
from ....agents.state import SingleDocState


def _make_columns_unique(columns: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    unique_columns: list[str] = []
    for column in columns:
        if column not in seen:
            seen[column] = 0
            unique_columns.append(column)
            continue
        seen[column] += 1
        unique_columns.append(f"{column}_{seen[column]}")
    return unique_columns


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
        file_path = state["file_path"]
        suffix = Path(file_path).suffix.lower()
        fallback_errors: list[str] = [f"Docling parse failed: {str(e)}"]
        try:
            if suffix == ".pdf":
                import fitz
                document = fitz.open(file_path)
                text_parts = []
                for page in document:
                    # Group spans by their Y-coordinate to reconstruct rows
                    data = page.get_text("dict")
                    lines: dict[float, list[str]] = {}
                    for block in data["blocks"]:
                        if "lines" not in block:
                            continue
                        for line in block["lines"]:
                            y0 = round(line["bbox"][1], 1)
                            if y0 not in lines:
                                lines[y0] = []
                            # Merge spans into a single line
                            line_text = " ".join([span["text"] for span in line["spans"]])
                            lines[y0].append(line_text)
                    
                    # Sort lines by Y-coordinate
                    sorted_y = sorted(lines.keys())
                    rows = ["  ".join(lines[y]) for y in sorted_y]
                    page_text = "\n".join(rows)
                    text_parts.append(page_text)

                raw_content = "\n\n--- Page Break ---\n\n".join(text_parts).strip()
                if raw_content:
                    return {
                        "raw_content": raw_content,
                        "raw_rows": [],
                        "errors": fallback_errors,
                        "current_node": "parse_docling",
                    }
                fallback_errors.append("PyMuPDF fallback returned empty text.")
            elif suffix in (".docx", ".doc"):
                import docx2txt
                raw_content = (docx2txt.process(file_path) or "").strip()
                if raw_content:
                    return {
                        "raw_content": raw_content,
                        "raw_rows": [],
                        "errors": fallback_errors,
                        "current_node": "parse_docling",
                    }
                fallback_errors.append("docx2txt fallback returned empty text.")
            else:
                fallback_errors.append(f"No fallback parser available for {suffix or 'unknown'} format.")
        except Exception as fallback_exception:
            fallback_errors.append(f"Fallback parser failed: {str(fallback_exception)}")

        return {
            "raw_content": "",
            "raw_rows": [],
            "errors": fallback_errors,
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
        df.columns = _make_columns_unique(list(df.columns))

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
