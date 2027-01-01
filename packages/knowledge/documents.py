from io import BytesIO
from pathlib import PurePath
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_DOCUMENT_CHARACTERS = 50_000
_MAX_ARCHIVE_BYTES = 24 * 1024 * 1024


class DocumentParseError(ValueError):
    pass


def parse_document(filename: str, payload: bytes) -> str:
    if not filename or any(ord(ch) < 32 for ch in filename) or "/" in filename or "\\" in filename:
        raise DocumentParseError("Use a document filename without a path")
    if not 0 < len(payload) <= MAX_FILE_BYTES:
        raise DocumentParseError("Document is empty or exceeds the upload limit")
    extension = PurePath(filename).suffix.casefold()
    source = BytesIO(payload)
    try:
        if extension in {".txt", ".md", ".markdown"}:
            content = payload.decode("utf-8-sig")
            if "\x00" in content:
                raise DocumentParseError("Text documents must not contain binary data")
        elif extension in {".docx", ".xlsx"}:
            with ZipFile(source) as archive:
                parts = archive.infolist()
                if len(parts) > 256 or sum(part.file_size for part in parts) > _MAX_ARCHIVE_BYTES:
                    raise DocumentParseError("Document archive exceeds extraction limits")
            source.seek(0)
            content = _word_text(source) if extension == ".docx" else _sheet_text(source)
        elif extension == ".pdf":
            content = _pdf_text(source)
        else:
            raise DocumentParseError("Supported types: TXT, Markdown, DOCX, PDF and XLSX")
    except DocumentParseError:
        raise
    except (
        BadZipFile, UnicodeDecodeError, InvalidFileException, PackageNotFoundError, ParseError,
        PyPdfError, XMLSyntaxError, KeyError, ValueError,
    ) as exc:
        raise DocumentParseError("File could not be parsed as the indicated type") from exc
    content = content.strip()
    if not content:
        raise DocumentParseError("No extractable text; scanned PDF and OCR are not supported")
    if len(content) > MAX_DOCUMENT_CHARACTERS:
        raise DocumentParseError("Extracted text exceeds the indexing limit")
    return content


def _word_text(source: BytesIO) -> str:
    document = Document(source)
    return "\n".join([
        *(paragraph.text for paragraph in document.paragraphs),
        *(" | ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows),
    ])


def _sheet_text(source: BytesIO) -> str:
    workbook = load_workbook(source, read_only=True, data_only=True, keep_links=False)
    try:
        if len(workbook.worksheets) > 12:
            raise DocumentParseError("Workbooks may contain at most 12 sheets")
        lines = []
        for sheet in workbook.worksheets:
            if (sheet.max_row or 0) > 2000 or (sheet.max_column or 0) > 64:
                raise DocumentParseError("Sheet exceeds the 2000 by 64 cell limit")
            rows = sheet.iter_rows(max_row=2001, max_col=min(sheet.max_column or 64, 64), values_only=True)
            section = []
            for index, row in enumerate(rows, 1):
                if not any(cell is not None for cell in row):
                    continue
                if index > 2000:
                    raise DocumentParseError("Sheet exceeds the 2000 row limit")
                section.append(" | ".join("" if cell is None else str(cell) for cell in row).rstrip(" |"))
            if section:
                lines.extend((f"# {sheet.title}", *section))
        return "\n".join(lines)
    finally:
        workbook.close()


def _pdf_text(source: BytesIO) -> str:
    reader = PdfReader(source, strict=True)
    if reader.is_encrypted or len(reader.pages) > 40:
        raise DocumentParseError("Encrypted PDFs or PDFs longer than 40 pages are not supported")
    sections = []
    for index, page in enumerate(reader.pages, 1):
        text = page.extract_text().strip()
        if text:
            sections.extend((f"# Page {index}", text))
    return "\n\n".join(sections)
