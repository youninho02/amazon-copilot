"""Read opportunity files into source-labelled chunks with CSV-encoded tables."""

import csv
import re
from calendar import month_abbr
from collections.abc import Iterable, Iterator
from datetime import date
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from io import BytesIO, StringIO
from pathlib import PurePath
from typing import NotRequired, TypedDict

from docx import Document
from docx.table import Table
from openpyxl import load_workbook
from pptx import Presentation


class Chunk(TypedDict):
    """Source text and, when explicit, the date of the document or message."""

    doc: str
    section: str
    text: str
    date_if_any: str | None
    read_question: NotRequired[str]


class IngestError(ValueError):
    """A file could not be read as a supported opportunity document."""


_Section = tuple[str, str, str | None]
_MONTHS = {name.lower(): number for number, name in enumerate(month_abbr) if name}
_NAMED_DATE = re.compile(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\b")
_MONTH_FIRST_DATE = re.compile(r"\b([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})\b")
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DATED_FIELD = re.compile(r"^(Date|Sent|Issued|Last updated):[ \t]*(.+)$", re.I | re.M)
_MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*(.*)$")
_PERCENT_FORMAT = re.compile(r"^0(?:\.(0+))?(\\)?%$")


def parse_source_date(text: str) -> str | None:
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (ValueError, OverflowError):
        pass

    iso = _ISO_DATE.search(text)
    if iso:
        try:
            return date.fromisoformat(iso[0]).isoformat()
        except ValueError:
            return None

    for pattern, day_group, month_group in ((_NAMED_DATE, 1, 2), (_MONTH_FIRST_DATE, 2, 1)):
        named = pattern.search(text)
        if named and (month := _MONTHS.get(named[month_group][:3].lower())):
            try:
                return date(int(named[3]), month, int(named[day_group])).isoformat()
            except ValueError:
                return None
    return None


def _dated_heading(text: str) -> str | None:
    match = _ISO_DATE.match(text) or _NAMED_DATE.match(text)
    if not match:
        return None
    title = text[match.end():].lstrip()
    if not title or title.startswith(("·", "—", "–", "-", "|", ":")):
        return parse_source_date(text)
    return None


def _table_text(rows: Iterable[Iterable[object]]) -> str:
    """Encode rows as CSV, preserving cell boundaries and embedded line breaks."""
    output = StringIO(newline="")
    csv.writer(output).writerows(rows)
    return output.getvalue().removesuffix("\r\n").replace("\r\n", "\n")


def _decode(contents: bytes) -> str:
    if contents.startswith((b"\xff\xfe", b"\xfe\xff")):
        return contents.decode("utf-16")
    try:
        return contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contents.decode("cp1252")


def _docx_sections(contents: bytes) -> Iterator[_Section]:
    document = Document(BytesIO(contents))
    heading = section = "Document"
    document_date = source_date = None
    paragraphs = []
    table_number = email_number = 0

    for block in document.iter_inner_content():
        if isinstance(block, Table):
            if paragraphs:
                yield section, "\n\n".join(paragraphs), source_date
                paragraphs.clear()
            rows = [
                [""] * row.grid_cols_before + [cell.text for cell in row.cells]
                + [""] * row.grid_cols_after
                for row in block.rows
            ]
            table_number += 1
            header = "\n".join(cell for row in rows for cell in row)
            dated = _DATED_FIELD.search(header)
            if re.match(r"^From:", header, re.I) and dated:
                email_number += 1
                subject = re.search(r"^Subject:[ \t]*(.+)$", header, re.I | re.M)
                section = f"{heading} / Email {email_number}"
                if subject:
                    section += f" — {subject[1].strip()}"
                source_date = parse_source_date(dated[2])
            if header.strip():
                yield f"{section} / Table {table_number}", _table_text(rows), source_date
            continue

        text = block.text.strip()
        if not text:
            if block._element.xpath(".//w:drawing") and re.search(
                r"\b(?:volumes?|forecasts?|lots?|weights?|dimensions?|appendix|annex|data|shipments?)\b", section, re.I
            ):
                if paragraphs:
                    yield section, "\n\n".join(paragraphs), source_date
                    paragraphs.clear()
                yield f"{section} / embedded image", "", source_date
            continue
        style = block.style
        is_heading = style is not None and style.style_id.startswith(("Heading", "Title"))
        dated = _DATED_FIELD.match(text)
        note_date = _dated_heading(text)
        if is_heading or dated or note_date:
            if paragraphs:
                yield section, "\n\n".join(paragraphs), source_date
                paragraphs.clear()
            if dated:
                source_date = parse_source_date(dated[2])
                if dated[1].casefold() == "issued":
                    document_date = source_date
            elif is_heading:
                heading = section = text
                source_date = note_date or document_date
            else:
                section = f"{heading} / {text}"
                source_date = note_date
        paragraphs.append(text)

    if paragraphs:
        yield section, "\n\n".join(paragraphs), source_date


def _slide_shapes(shapes):
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _slide_shapes(shape.shapes)
        else:
            yield shape


def _pptx_sections(contents: bytes) -> Iterator[_Section]:
    for number, slide in enumerate(Presentation(BytesIO(contents)).slides, 1):
        section = f"Slide {number}"
        title = slide.shapes.title
        if title is not None and title.text.strip():
            section += f" / {title.text.strip()}"
        paragraphs = []
        table_number = 0
        for shape in _slide_shapes(slide.shapes):
            if shape.has_table:
                if paragraphs:
                    yield section, "\n\n".join(paragraphs), None
                    paragraphs.clear()
                table_number += 1
                rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
                if any(cell.strip() for row in rows for cell in row):
                    yield f"{section} / Table {table_number}", _table_text(rows), None
            elif shape.has_text_frame and shape.text.strip():
                paragraphs.append(shape.text.strip())
        if paragraphs:
            yield section, "\n\n".join(paragraphs), None
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame
            if notes is not None and notes.text.strip():
                yield f"{section} / Speaker notes", notes.text.strip(), None


def _spreadsheet_value(cell) -> object:
    if cell.value is None:
        return ""
    percent = _PERCENT_FORMAT.fullmatch(cell.number_format or "")
    if percent and isinstance(cell.value, (int, float)):
        precision = len(percent[1] or "")
        if percent[2]:
            return f"{cell.value:.{precision}f}%"
        return f"{cell.value:.{precision}%}"
    return cell.value


def _xlsx_sections(contents: bytes) -> Iterator[_Section]:
    workbook = load_workbook(BytesIO(contents), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            rows = []
            for source_row in sheet.iter_rows():
                row = [_spreadsheet_value(cell) for cell in source_row]
                while row and row[-1] == "":
                    row.pop()
                rows.append(row)
            while rows and not rows[-1]:
                rows.pop()
            if rows:
                width = max(map(len, rows))
                yield f"Sheet: {sheet.title}", _table_text(
                    row + [""] * (width - len(row)) for row in rows
                ), None
    finally:
        workbook.close()


def _csv_sections(contents: bytes) -> Iterator[_Section]:
    text = _decode(contents)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(StringIO(text, newline=""), dialect, strict=True))
    if any(cell.strip() for row in rows for cell in row):
        yield "Table", _table_text(rows), None


def _pdf_sections(contents: bytes) -> Iterator[_Section]:
    import pdfplumber

    with pdfplumber.open(BytesIO(contents)) as document:
        for number, page in enumerate(document.pages, 1):
            section = f"Page {number}"
            tables = page.find_tables()

            def outside_tables(obj):
                if obj["object_type"] != "char":
                    return True
                x = (obj["x0"] + obj["x1"]) / 2
                y = (obj["top"] + obj["bottom"]) / 2
                return not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in boxes)

            boxes = [table.bbox for table in tables]
            body = page.filter(outside_tables) if tables else page
            text = (body.extract_text() or "").strip()
            if text:
                yield section, text, None
            if not tables and (not text or (page.images and len(text) < 80)):
                yield section, "", None
            for table_number, table in enumerate(tables, 1):
                rows = table.extract()
                if any(cell and cell.strip() for row in rows for cell in row):
                    yield f"{section} / Table {table_number}", _table_text(rows), None


def _text_sections(contents: bytes, markdown: bool = False) -> Iterator[_Section]:
    section = "Document"
    source_date = None
    lines = []
    fence = None
    for number, line in enumerate(_decode(contents).splitlines(), 1):
        fence_match = _FENCE.match(line) if markdown else None
        if fence_match:
            marker, suffix = fence_match.groups()
            if fence is None:
                fence = marker
            elif marker.startswith(fence) and not suffix:
                fence = None
            lines.append(line)
            continue

        if fence is None:
            title = _MARKDOWN_HEADING.match(line) if markdown else None
            field = _DATED_FIELD.match(line)
            note_date = _dated_heading(line)
            if title or field or note_date:
                text = "\n".join(lines).strip()
                if text:
                    yield section, text, source_date
                lines.clear()
                section = f"{title[1]} (line {number})" if title else f"Line {number}"
                source_date = (
                    parse_source_date(field[2]) if field else
                    _dated_heading(title[1]) if title else note_date
                )
        lines.append(line)

    text = "\n".join(lines).strip()
    if text:
        yield section, text, source_date


def _markdown_sections(contents: bytes) -> Iterator[_Section]:
    yield from _text_sections(contents, markdown=True)


def _eml_sections(contents: bytes) -> Iterator[_Section]:
    message = BytesParser(policy=policy.default).parsebytes(contents)
    subject = message.get("Subject")
    section = f"Email / {subject}" if subject else "Email"
    headers = [
        f"{name}: {message[name]}" for name in ("From", "To", "Cc", "Date", "Subject")
        if message[name]
    ]
    part = message.get_body(preferencelist=("plain", "html"))
    body = part.get_content().strip() if part is not None else ""
    text = "\n\n".join(filter(None, ("\n".join(headers), body)))
    if text:
        yield section, text, parse_source_date(str(message.get("Date", "")))


_READERS = {
    "docx": _docx_sections,
    "pptx": _pptx_sections,
    "xlsx": _xlsx_sections,
    "csv": _csv_sections,
    "pdf": _pdf_sections,
    "txt": _text_sections,
    "md": _markdown_sections,
    "eml": _eml_sections,
}
FILE_TYPES = tuple(_READERS)


def ingest_file(filename: str, contents: bytes) -> list[Chunk]:
    """Parse one named file into prose and table chunks labelled by location."""
    file_type = PurePath(filename).suffix.lower().lstrip(".")
    reader = _READERS.get(file_type)
    if reader is None:
        raise IngestError(f"{filename}: unsupported file format.")
    try:
        chunks = [
            (Chunk(doc=filename, section=section, text=text, date_if_any=source_date) if text else
             Chunk(doc=filename, section=section, text="", date_if_any=source_date,
                   read_question=f"Can you provide readable text or a machine-readable copy of {filename}, {section}?"))
            for section, text, source_date in reader(contents)
        ]
    except Exception as error:
        raise IngestError(f"{filename}: could not read this {file_type.upper()} file.") from error
    if not chunks and file_type in {"docx", "pdf", "pptx"}:
        return [Chunk(doc=filename, section="Document", text="", date_if_any=None,
                      read_question=f"Can you provide a text-searchable copy of {filename} with its parcel counts, periods, destinations and packed limits?")]
    if not chunks:
        raise IngestError(f"{filename}: no readable text or tables found.")
    return chunks


def ingest_files(files: Iterable[tuple[str, bytes]]) -> list[Chunk]:
    """Parse the inputs for one opportunity in the order they were supplied."""
    return [chunk for filename, contents in files for chunk in ingest_file(filename, contents)]
