import csv
import os
import re
from docx import Document as DocxDocument
import fitz  # PyMuPDF
from openpyxl import load_workbook

from ingestion.notes_loader import load_notes_text
from ingestion.website_loader import load_website
from llm.vision_client import VisionClient

MAX_VISION_PAGES_PER_PDF = 10


def _load_spreadsheet_rows(
    sheet_name: str,
    rows: list[list],
    source_name: str,
) -> list[dict]:
    cleaned_rows = [
        [str(cell).strip() if cell is not None else "" for cell in row]
        for row in rows
        if any(cell is not None and str(cell).strip() != "" for cell in row)
    ]
    if len(cleaned_rows) < 2:
        return []

    headers = [
        h if h else f"Column_{idx + 1}"
        for idx, h in enumerate(cleaned_rows[0])
    ]
    data_rows = cleaned_rows[1:]

    documents = []
    numeric_stats: dict[str, list[float]] = {h: [] for h in headers}
    formatted_lines = []

    for row_idx, row in enumerate(data_rows, start=2):
        pairs = []
        for col_idx, header in enumerate(headers):
            val = row[col_idx] if col_idx < len(row) else ""
            if val != "":
                pairs.append(f"{header}: {val}")
                try:
                    num = float(val.replace(",", "").replace("₹", "").replace("$", ""))
                    numeric_stats[header].append(num)
                except ValueError:
                    pass
        if pairs:
            formatted_lines.append(f"Sheet: {sheet_name} | Row {row_idx} | " + " | ".join(pairs))

    if not formatted_lines:
        return []

    summary_parts = [
        f"Spreadsheet Summary for '{source_name}' (Sheet: '{sheet_name}'):",
        f"- Total data rows: {len(formatted_lines)}",
        f"- Columns: {', '.join(headers)}",
    ]
    for header, nums in numeric_stats.items():
        if len(nums) >= 2:
            total = sum(nums)
            avg = total / len(nums)
            summary_parts.append(
                f"- {header} stats -> Total: {total:,.2f}, Average: {avg:,.2f}, "
                f"Min: {min(nums):,.2f}, Max: {max(nums):,.2f}"
            )

    documents.append({
        "text": "\n".join(summary_parts),
        "metadata": {
            "source_name": source_name,
            "source_type": "EXCEL",
            "sheet": sheet_name,
        },
    })

    for start in range(0, len(formatted_lines), 15):
        documents.append({
            "text": "\n".join(formatted_lines[start : start + 15]),
            "metadata": {
                "source_name": source_name,
                "source_type": "EXCEL",
                "sheet": sheet_name,
            },
        })

    return documents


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
            combined_parts.append(f"[Extracted Visual / Image Content - Page {page_idx}]\n{vision_text}")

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


def auto_load_file(file_path: str, source_name: str) -> list[dict]:
    """Automatically detect file format and extract structured documents."""
    ext = os.path.splitext(source_name)[1].lower()

    if ext == ".pdf":
        return _load_hybrid_pdf(file_path, source_name)

    if ext in (".xlsx", ".xlsm"):
        wb = load_workbook(file_path, data_only=True, read_only=True)
        all_docs = []
        for sheet_name in wb.sheetnames:
            rows = [list(r) for r in wb[sheet_name].iter_rows(values_only=True)]
            all_docs.extend(_load_spreadsheet_rows(sheet_name, rows, source_name))
        wb.close()
        return all_docs

    if ext == ".csv":
        with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
            rows = list(csv.reader(f))
        return _load_spreadsheet_rows("CSV", rows, source_name)

    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return _load_image_file(file_path, source_name)

    if ext == ".docx":
        return _load_docx_file(file_path, source_name)

    # Fallback for .txt, .md, .json, .py, .csv-like text, etc.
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