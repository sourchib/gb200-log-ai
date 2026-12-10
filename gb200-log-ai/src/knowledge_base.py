from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from src.prefilter import LogSnippet

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DIR = PROJECT_ROOT / "dokumen_xid"
SOP_PATH = REFERENCE_DIR / "SOP GB200 All.pdf"
XID_CATALOG_PATH = REFERENCE_DIR / "Xid-Catalog.xlsx"
XID_PATTERN = re.compile(r"\bXID\s*#?\s*(\d+)\b", re.IGNORECASE)
MAX_REFERENCE_CHARS = 10000


class KnowledgeBaseError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _load_sop_pages() -> tuple[str, ...]:
    try:
        pages = tuple((page.extract_text() or "").strip() for page in PdfReader(SOP_PATH).pages)
    except (OSError, PdfReadError) as exc:
        raise KnowledgeBaseError(f"Tidak dapat membaca {SOP_PATH.name}.") from exc
    if not any(pages):
        raise KnowledgeBaseError(
            f"{SOP_PATH.name} tidak memiliki teks yang dapat diekstrak; gunakan PDF berteks/OCR."
        )
    return pages


@lru_cache(maxsize=1)
def _load_xid_rows() -> tuple[dict[str, str], ...]:
    try:
        workbook = load_workbook(XID_CATALOG_PATH, read_only=True, data_only=True)
    except (OSError, BadZipFile, InvalidFileException) as exc:
        raise KnowledgeBaseError(f"Tidak dapat membaca {XID_CATALOG_PATH.name}.") from exc

    try:
        if "XIDs" not in workbook.sheetnames:
            raise KnowledgeBaseError(f"Sheet 'XIDs' tidak ditemukan di {XID_CATALOG_PATH.name}.")
        sheet = workbook["XIDs"]
        rows = sheet.iter_rows(values_only=True)
        headers = next(rows, None)
        if not headers:
            raise KnowledgeBaseError(f"Sheet 'XIDs' kosong di {XID_CATALOG_PATH.name}.")
        normalized_headers = [
            re.sub(r"\s+", " ", str(value or "")).strip() for value in headers
        ]
        records = []
        for values in rows:
            record = {
                normalized_headers[index]: str(value).strip()
                for index, value in enumerate(values)
                if index < len(normalized_headers) and value is not None
            }
            if record.get("Code"):
                records.append(record)
        return tuple(records)
    finally:
        workbook.close()


def _xid_numbers(snippets: list[LogSnippet]) -> set[str]:
    return {
        match
        for snippet in snippets
        for match in XID_PATTERN.findall(snippet.content)
    }


def _format_xid_context(xid_numbers: set[str]) -> list[str]:
    if not xid_numbers:
        return []

    headers = (
        "Code",
        "Mnemonic",
        "Applies to GB-x00",
        "Tenant In-Operation Action",
        "Tenant Investigatory Action",
        "Trigger Conditions",
        'Description ("Unused" could mean ID is deprecated or A100 or earlier)',
    )
    rows = _load_xid_rows()
    matching = [
        row
        for row in rows
        if row.get("Type (XID/SXID)", "").strip().upper() == "XID"
        and row.get("Code", "").strip() in xid_numbers
    ]
    if not matching:
        return [f"XID yang terdeteksi: {', '.join(sorted(xid_numbers, key=int))}; tidak ada baris katalog yang cocok."]

    result = ["Katalog XID (cek applicability dan tindakan; bukan bukti diagnosis):"]
    for row in matching[:8]:
        fields = [f"{header}: {row.get(header, 'N/A')}" for header in headers if row.get(header)]
        result.append("- " + "; ".join(fields))
    return result


def _format_sop_context(snippets: list[LogSnippet], xid_numbers: set[str]) -> list[str]:
    pages = _load_sop_pages()
    terms = {"hmc": 2, "sdr": 2, "sdl": 2, "sel": 1, "xid": 2}
    for term in ("power", "thermal", "fan", "gpu", "nvlink", "shelf", "sensor"):
        if any(term in snippet.content.lower() for snippet in snippets):
            terms[term] = 1
    for number in xid_numbers:
        terms[number] = 4

    scored_pages = []
    for page_number, text in enumerate(pages, start=1):
        lowered = text.lower()
        score = sum(
            weight * len(re.findall(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", lowered))
            for term, weight in terms.items()
        )
        if score:
            scored_pages.append((score, page_number, text))

    result = ["SOP GB200 (prosedur relevan; bukan bukti kondisi aktual):"]
    for _, page_number, text in sorted(scored_pages, reverse=True)[:4]:
        excerpt = re.sub(r"\s+", " ", text)[:2200]
        result.append(f"- Halaman {page_number}: {excerpt}")
    return result


def build_reference_context(snippets: list[LogSnippet]) -> str:
    xid_numbers = _xid_numbers(snippets)
    sections = _format_xid_context(xid_numbers) + _format_sop_context(snippets, xid_numbers)
    context = "\n".join(sections)
    if len(context) > MAX_REFERENCE_CHARS:
        context = context[:MAX_REFERENCE_CHARS].rsplit(" ", 1)[0]
    return (
        "## Referensi Lokal\n"
        "Gunakan ini hanya untuk interpretasi dan langkah pemeriksaan; bukti harus tetap berasal "
        "dari segmen log yang disertakan.\n"
        f"{context}"
    )
