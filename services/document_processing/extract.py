"""Turn a PDF, DOCX or TXT file into blocks. Page numbers are only given for PDFs."""

import re
import unicodedata
from collections import Counter

from .types import Block, DocumentError, Extracted

MAX_PAGES = 1000
MIN_CHARS_PER_PAGE = 20
NEEDS_OCR = "This file has almost no readable text. It looks scanned, and OCR is not supported."
UNREADABLE = "This file is damaged and cannot be read."
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")


def clean(text):
    text = CONTROL.sub("", unicodedata.normalize("NFC", text))
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def table_block(rows, page=None):
    lines = [" | ".join(clean((cell or "").replace("\n", " ")) for cell in row) for row in rows]
    lines = tuple(line for line in lines if line.strip(" |"))
    return Block("\n".join(lines), page, rows=lines) if lines else None


def extract(file, suffix):
    """`file` is a binary file object; `suffix` is .pdf, .docx or .txt."""
    found = {".pdf": _pdf, ".docx": _docx, ".txt": _txt}[suffix](file)
    if not found.blocks:
        raise DocumentError(NEEDS_OCR if suffix == ".pdf" else "This file has no text in it.")
    return found


def _txt(file):
    try:
        text = file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DocumentError("This text file is not saved as UTF-8.") from None
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    return Extracted([Block(clean(part)) for part in parts if clean(part)])


def _docx(file):
    from docx import Document
    from docx.table import Table

    try:
        document = Document(file)
        blocks = []
        for item in document.iter_inner_content():
            if isinstance(item, Table):
                block = table_block([[cell.text for cell in row.cells] for row in item.rows])
            else:
                style = (item.style.name if item.style else "") or ""
                text = clean(item.text)
                block = Block(text, heading=style.startswith(("Heading", "Title")))
            if block and block.text:
                blocks.append(block)
        return Extracted(blocks)
    except Exception as exc:
        raise DocumentError(UNREADABLE) from exc


def _pdf(file):
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    from pdfplumber.utils.exceptions import PdfminerException

    try:
        with pdfplumber.open(file) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise DocumentError(f"This file has more than {MAX_PAGES:,} pages.")
            pages = []
            for page in pdf.pages:
                pages.append(_read_page(page))
                page.close()
    except DocumentError:
        raise
    except PdfminerException as exc:
        if exc.args and isinstance(exc.args[0], PDFPasswordIncorrect):
            raise DocumentError("This file is password-protected. Upload an open copy.") from exc
        raise DocumentError(UNREADABLE) from exc
    except Exception as exc:
        raise DocumentError(UNREADABLE) from exc
    return _assemble(pages)


def _read_page(page):
    """Items as (top, height, size, bold, text) lines or (top, rows) tables, plus the height."""
    tables = page.find_tables()
    boxes = [table.bbox for table in tables]

    def outside(item):
        if item["object_type"] != "char":
            return True
        x, y = (item["x0"] + item["x1"]) / 2, (item["top"] + item["bottom"]) / 2
        return not any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)

    items = []
    for line in page.filter(outside).extract_text_lines(return_chars=True):
        chars = line["chars"]
        text = clean(line["text"])
        if text and chars:
            size = round(Counter(round(c["size"], 1) for c in chars).most_common(1)[0][0], 1)
            bold = sum("bold" in c["fontname"].lower() for c in chars) > len(chars) / 2
            items.append(
                {
                    "top": line["top"],
                    "bottom": line["bottom"],
                    "size": size,
                    "bold": bold,
                    "text": text,
                }
            )
    for table in tables:
        items.append({"top": table.bbox[1], "bottom": table.bbox[3], "rows": table.extract()})
    return sorted(items, key=lambda item: item["top"]), page.height


def _margin_key(text):
    return re.sub(r"\d+", "#", text.lower())


def _running_lines(pages):
    """Headers and footers: the same line, ignoring numbers, on at least half of the pages."""
    if len(pages) < 4:
        return set()
    seen = Counter()
    for items, height in pages:
        edge = height * 0.1
        seen.update(
            {
                _margin_key(item["text"])
                for item in items
                if "text" in item and (item["bottom"] < edge or item["top"] > height - edge)
            }
        )
    return {key for key, count in seen.items() if count >= len(pages) / 2}


def _assemble(pages):
    running = _running_lines(pages)
    sizes = Counter()
    for items, _ in pages:
        for item in items:
            if "text" in item:
                sizes[item["size"]] += len(item["text"])
    body = sizes.most_common(1)[0][0] if sizes else 0

    blocks, empty = [], []
    for number, (items, height) in enumerate(pages, start=1):
        edge, before = height * 0.1, len(blocks)
        paragraph, last = [], None

        def flush(paragraph=paragraph, number=number):
            if paragraph:
                blocks.append(Block(" ".join(paragraph), number))
                paragraph.clear()

        for item in items:
            if "rows" in item:
                flush()
                if block := table_block(item["rows"], number):
                    blocks.append(block)
                last = None
                continue
            at_edge = item["bottom"] < edge or item["top"] > height - edge
            if at_edge and _margin_key(item["text"]) in running:
                continue
            if _is_heading(item, body):
                flush()
                blocks.append(Block(item["text"], number, heading=True))
                last = None
                continue
            line_height = item["bottom"] - item["top"]
            if last and item["top"] - last["bottom"] > line_height * 0.8:
                flush()
            paragraph.append(item["text"])
            last = item
        flush()
        if len(blocks) == before:
            empty.append(number)

    text = "".join(block.text for block in blocks)
    if len(text) < MIN_CHARS_PER_PAGE * len(pages) or len(empty) > len(pages) / 2:
        raise DocumentError(NEEDS_OCR)
    if text.count("(cid:") * 6 > len(text) * 0.02:
        raise DocumentError("The fonts in this file cannot be converted to text.")
    return Extracted(blocks, len(pages), empty)


def _is_heading(item, body):
    text = item["text"]
    if len(text) > 120 or text.endswith((".", ",", ";")) or not re.search(r"[^\W\d_]", text):
        return False
    return item["size"] >= body * 1.15 or (item["bold"] and item["size"] >= body)
