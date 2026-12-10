import csv
import os
import re

from docx import Document as DocxDocument
import fitz  # PyMuPDF
from openpyxl import load_workbook
import xlrd

from ingestion.notes_loader import load_notes_text
from ingestion.website_loader import load_website
from llm.vision_client import VisionClient
from vectorstore.sql_store import UserSQLStore

MAX_VISION_PAGES_PER_PDF = 10


def _extract_raw_sheets(file_path: str, ext: str) -> list[tuple[str, list[list]]]:
    """Return list of (sheet_name, rows) for .xlsx, .xlsm, .xls, and .csv."""
    if ext == ".csv":
        with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
            return [("CSV", list(csv.reader(f)))]

    if ext in (".xlsx", ".xlsm"):
        wb = load_workbook(file_path, data_only=True, read_only=True)
        sheets = [
            (name, [list(r) for r in wb[name].iter_rows(values_only=True)])
            for name in wb.sheetnames
        ]
        wb.close()
        return sheets

    if ext == ".xls":
        book = xlrd.open_workbook(file_path)
        sheets = []
        for sheet in book.sheets():
            rows = [sheet.row_values(r_idx) for r_idx in range(sheet.nrows)]
            sheets.append((sheet.name, rows))
        return sheets

    return []


def _load_hybrid_pdf(file_path: str, source_name: str) -> list[dict]:
    """Extract selectable text AND run Groq Vision on scanned pages or embedded images."""
    doc = fitz.open(file_path)
    vision = VisionClient()
    vision_calls = 0
    documents = []

    for page_idx, page in enumerate(doc, start=1):
        selectable_text = page.get_text("text").strip()
        embedded_images = page.get_images(full=True)

        # Trigger Vision if page is scanned (< 60 chars) OR contains embedded images/charts
        needs_vision = (len(selectable_text) < 60) or (len(embedded_images) > 0)
        vision_text = ""

        if needs_vision and vision_calls < MAX_VISION_PAGES_PER_PDF:
            pix = page.get_pixmap(dpi=150)
            png_bytes = pix.tobytes("png")
            vision_text = vision.extract_text_from_image(
                png_bytes,
                mime_type="image/png",
                context_hint=f"Page {page_idx} of PDF '{source_name}'",
            )
            vision_calls += 1

        combined_parts = []
        if selectable_text:
            combined_parts.append(selectable_text)
        if vision_text and vision_text not in selectable_text:
            combined_parts.append(
                f"[Extracted Visual / Image Content - Page {page_idx}]\n{vision_text}"
            )

        full_page_text = "\n\n".join(combined_parts).strip()
        if full_page_text:
            documents.append({
                "text": full_page_text,
                "metadata": {
                    "source_name": source_name,
                    "source_type": "PDF",
                    "page": page_idx,
                },
            })

    doc.close()
    return documents


def _load_image_file(file_path: str, source_name: str) -> list[dict]:
    ext = os.path.splitext(file_path)[1].lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    mime_type = mime_map.get(ext, "image/png")

    with open(file_path, "rb") as f:
        img_bytes = f.read()

    vision = VisionClient()
    extracted = vision.extract_text_from_image(
        img_bytes,
        mime_type=mime_type,
        context_hint=f"Image file '{source_name}'",
        raise_on_error=True,
    )
    if not extracted:
        return []

    return [{
        "text": extracted,
        "metadata": {
            "source_name": source_name,
            "source_type": "IMAGE",
        },
    }]


def _load_docx_file(file_path: str, source_name: str) -> list[dict]:
    doc = DocxDocument(file_path)
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]

    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    full_text = "\n\n".join(parts).strip()
    if not full_text:
        return []

    return [{
        "text": full_text,
        "metadata": {
            "source_name": source_name,
            "source_type": "DOCX",
        },
    }]


def auto_load_file(
    file_path: str,
    source_name: str,
    user_id: str,
    source_id: str,
) -> list[dict]:
    """Automatically detect file format and route structured tables to SQLite and text/visuals to FAISS."""
    ext = os.path.splitext(source_name)[1].lower()

    if ext in (".xlsx", ".xlsm", ".xls", ".csv"):
        sheets = _extract_raw_sheets(file_path, ext)
        sql_store = UserSQLStore(user_id)
        all_docs = []

        for sheet_name, rows in sheets:
            meta_info = sql_store.ingest_sheet(source_id, source_name, sheet_name, rows)
            if meta_info:
                all_docs.append({
                    "text": (
                        f"Structured Spreadsheet '{source_name}' (Sheet: '{sheet_name}') "
                        f"loaded into SQL table '{meta_info['table_name']}' with "
                        f"{meta_info['row_count']} rows and columns: {', '.join(meta_info['columns'])}."
                    ),
                    "metadata": {
                        "source_name": source_name,
                        "source_type": "EXCEL",
                        "sheet": sheet_name,
                    },
                })
        return all_docs

    if ext == ".pdf":
        return _load_hybrid_pdf(file_path, source_name)

    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return _load_image_file(file_path, source_name)

    if ext == ".docx":
        return _load_docx_file(file_path, source_name)

    # Fallback for .txt, .md, .json, .py, etc.
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read().strip()
    if not raw_text:
        return []

    return [{
        "text": raw_text,
        "metadata": {
            "source_name": source_name,
            "source_type": "NOTE",
        },
    }]


def parse_smart_text_input(raw_text: str) -> tuple[list[str], str]:
    """Extract all URLs from user text and return (urls, remaining_note_text)."""
    url_pattern = re.compile(r"https?://[^\s<>\"']+")
    urls = list(dict.fromkeys(url_pattern.findall(raw_text)))
    remaining = url_pattern.sub("", raw_text).strip()
    return urls, remaining